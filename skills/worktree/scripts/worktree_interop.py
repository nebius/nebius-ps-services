#!/usr/bin/env python3
"""Private cross-skill coordination for managed outer worktrees.

This module deliberately owns no public skill actions. It serializes temporary
coordinator leases with durable local-integration reservations so one managed
child has one lifecycle owner and one source branch has one integration at a
time.
"""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import stat
import subprocess
import tempfile
from typing import Any, Iterator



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
_load_skill_support('runtime', __file__, 'worktree/scripts/worktree_interop.py')

from worktree_state import (  # noqa: E402 — verified bootstrap precedes runtime imports
    StateError,
    checked_state_directory,
    fsync_directory,
    load_manifest,
)


from agent_runtime import agent_home  # noqa: E402


LEASE_SCHEMA = 5
RESERVATION_SCHEMA = 4
PREPARATION_SCHEMA = 1
LEASE_KIND = "coordinator"
LEASE_REMOVAL_SCHEMA = 1
LEASE_REMOVAL_KIND = "coordinator-removal"
PREPARATION_KIND = "integration-commit-preparation"
OWNER_KINDS = {"implement", "agentic-sdlc"}
LEASE_RECORD_STATES = {"active", "aggregation-ready", "released"}
RESOURCE_STATES = {"planned", "present", "absent"}
RESOURCE_KINDS = {"integration", "worker"}
INTEGRATION_STATES = {"planned", "present", "committing", "ready"}
PREPARATION_TARGETS = {"child", "source"}
PREPARATION_COMMIT_STATES = {"verified", "review-required"}
OBJECT_ID_RE = re.compile(r"^[0-9a-f]{40,64}$")
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
WORKTREE_NAME_RE = re.compile(r"^project-[a-z0-9](?:[a-z0-9-]{0,86}[a-z0-9])?$")


class InteropError(RuntimeError):
    """Private interop state is unsafe, conflicting, or incomplete."""


def _outer_branch(name: str) -> str:
    if WORKTREE_NAME_RE.fullmatch(name) is None:
        raise InteropError("managed outer name is invalid")
    return f"feature/{name.removeprefix('project-')}"


def _private_dir(path: Path, *, create: bool = True) -> None:
    if path.is_symlink():
        raise InteropError(f"interop directory must not be a symlink: {path}")
    if path.exists():
        if not path.is_dir():
            raise InteropError(f"interop directory must be a directory: {path}")
        try:
            canonical = path.resolve(strict=True)
        except OSError as error:
            raise InteropError(f"interop directory is unavailable: {path}") from error
        if canonical != path:
            raise InteropError(f"interop directory must be canonical: {path}")
    elif create:
        try:
            path.mkdir(parents=False, mode=0o700)
            fsync_directory(path.parent)
        except OSError as error:
            raise InteropError(f"could not create interop directory: {path}") from error
        if path.is_symlink() or path.resolve(strict=True) != path:
            raise InteropError(f"interop directory must be canonical: {path}")
    if create:
        try:
            path.chmod(0o700)
        except OSError as error:
            raise InteropError(f"could not secure interop directory: {path}") from error


def _atomic_json(path: Path, value: dict[str, object]) -> None:
    _private_dir(path.parent)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_name = handle.name
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary = Path(temporary_name)
        os.replace(temporary, path)
        fsync_directory(path.parent)
    except OSError as error:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)
        raise InteropError(f"could not persist interop state: {path}") from error


def _load_json(path: Path, label: str) -> dict[str, object] | None:
    if path.is_symlink():
        raise InteropError(f"{label} must not be a symlink: {path}")
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise InteropError(f"{label} is unreadable or invalid: {path}") from error
    if not isinstance(payload, dict):
        raise InteropError(f"{label} must contain an object: {path}")
    return payload


def _safe_scope(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise InteropError(f"{label} is invalid")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or value != path.as_posix():
        raise InteropError(f"{label} is invalid")
    return value


def scope_contains(outer: str, inner: str) -> bool:
    if outer == ".":
        return True
    outer_path = PurePosixPath(outer)
    inner_path = PurePosixPath(inner)
    return inner_path == outer_path or outer_path in inner_path.parents


def _absolute(value: object, label: str) -> str:
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise InteropError(f"{label} must be absolute")
    return str(Path(value).resolve())


def _resource_path(value: object) -> str:
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise InteropError("task lease resource path must be absolute")
    normalized = str(Path(value).resolve())
    if os.path.normpath(value) != value:
        raise InteropError("task lease resource path must be normalized")
    return normalized


def _token(value: object, label: str = "interop token") -> str:
    if not isinstance(value, str) or TOKEN_RE.fullmatch(value) is None:
        raise InteropError(f"{label} is invalid")
    return value


def _sha(value: object, label: str) -> str:
    if not isinstance(value, str) or OBJECT_ID_RE.fullmatch(value) is None:
        raise InteropError(f"{label} is invalid")
    return value


def _run_id(value: object) -> str:
    if not isinstance(value, str) or RUN_ID_RE.fullmatch(value) is None:
        raise InteropError("task run identity is invalid")
    return value


def _root(primary: Path, *, create: bool = False) -> Path:
    try:
        return checked_state_directory(primary, create=create)
    except RuntimeError as error:
        raise InteropError(str(error)) from error


def lease_path(primary: Path, name: str) -> Path:
    directory = _root(primary) / "leases"
    _private_dir(directory, create=False)
    return directory / f"{name}.json"


def lease_removal_path(primary: Path, name: str) -> Path:
    directory = _root(primary) / "lease-removals"
    _private_dir(directory, create=False)
    return directory / f"{name}.json"


def reservation_path(primary: Path, name: str) -> Path:
    directory = _root(primary) / "reservations"
    _private_dir(directory, create=False)
    return directory / f"{name}.json"


def preparation_path(primary: Path, name: str) -> Path:
    directory = _root(primary) / "integration-preparations"
    _private_dir(directory, create=False)
    return directory / f"{name}.json"


def _commit_transaction_root(primary: Path) -> Path:
    try:
        from worktree_operation import run
        completed = run(
            ["git", "-C", str(primary), "rev-parse", "--git-common-dir"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise InteropError("shared Git repository identity is unavailable") from error
    if completed.returncode != 0 or not completed.stdout.strip():
        raise InteropError("shared Git repository identity is unavailable")
    common = Path(completed.stdout.strip())
    if not common.is_absolute():
        common = primary / common
    try:
        common = common.resolve(strict=True)
    except OSError as error:
        raise InteropError("shared Git repository identity is unavailable") from error
    try:
        home = agent_home().resolve(strict=False)
    except ValueError as error:
        raise InteropError(str(error)) from error
    repo_key = hashlib.sha256(str(common).encode()).hexdigest()[:24]
    return home / "commit-transactions" / repo_key


def _commit_private_dir(path: Path) -> None:
    if path.is_symlink():
        raise InteropError(
            f"commit transaction directory must not be a symlink: {path}"
        )
    if not path.exists():
        if not path.parent.exists():
            _commit_private_dir(path.parent)
        try:
            path.mkdir(mode=0o700)
            fsync_directory(path.parent)
        except OSError as error:
            raise InteropError(
                f"could not create commit transaction directory: {path}"
            ) from error
    if not path.is_dir() or path.resolve(strict=True) != path:
        raise InteropError(f"commit transaction directory is invalid: {path}")
    try:
        path.chmod(0o700)
    except OSError as error:
        raise InteropError(
            f"could not secure commit transaction directory: {path}"
        ) from error


@contextmanager
def commit_repository_lock(primary: Path) -> Iterator[None]:
    """Serialize direct commits with managed Worktree ownership transitions."""

    root = _commit_transaction_root(primary)
    _commit_private_dir(root)
    path = root / ".lock"
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        raise InteropError(f"could not open shared commit lock: {path}") from error
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or (hasattr(os, "getuid") and metadata.st_uid != os.getuid())
        ):
            raise InteropError(f"shared commit lock must be a regular file: {path}")
        os.fchmod(descriptor, 0o600)
        __import__("worktree_operation").acquire_lock(descriptor)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


@contextmanager
def interop_lock(primary: Path) -> Iterator[None]:
    with commit_repository_lock(primary):
        root = _root(primary, create=True)
        path = root / ".interop.lock"
        flags = os.O_CREAT | os.O_RDWR
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(path, flags, 0o600)
        except OSError as error:
            raise InteropError(f"could not open interop lock: {path}") from error
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or (hasattr(os, "getuid") and metadata.st_uid != os.getuid())
            ):
                raise InteropError(f"interop lock must be a regular file: {path}")
            os.fchmod(descriptor, 0o600)
            __import__("worktree_operation").acquire_lock(descriptor)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


@contextmanager
def lifecycle_creation_lock(primary: Path) -> Iterator[None]:
    """Serialize managed lifecycle selection, creation, and activation."""

    root = _root(primary, create=True)
    path = root / ".lifecycle.lock"
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        raise InteropError(f"could not open lifecycle lock: {path}") from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise InteropError(f"lifecycle lock must be a regular file: {path}")
        os.fchmod(descriptor, 0o600)
        __import__("worktree_operation").acquire_lock(descriptor)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)




@contextmanager
def integration_transition_lock(primary: Path, name: str) -> Iterator[None]:
    """Serialize Git mutations for one child's durable integration attempt."""

    _outer_branch(name)
    directory = _root(primary, create=True) / "integration-locks"
    _private_dir(directory)
    path = directory / f"{name}.lock"
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        raise InteropError(
            f"could not open integration transition lock: {path}"
        ) from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise InteropError(
                f"integration transition lock must be a regular file: {path}"
            )
        os.fchmod(descriptor, 0o600)
        __import__("worktree_operation").acquire_lock(descriptor)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _validate_resource(value: object, owner_kind: str) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {
        "kind",
        "path",
        "branch",
        "state",
    }:
        raise InteropError("task lease resource fields are invalid")
    kind = value.get("kind")
    branch = value.get("branch")
    state = value.get("state")
    if kind not in RESOURCE_KINDS:
        raise InteropError("task lease resource kind is invalid")
    patterns = {
        "implement": r"codex/implement/[A-Za-z0-9._/-]+",
        "agentic-sdlc": r"codex/agentic-sdlc/[A-Za-z0-9._/-]+",
    }
    if (
        not isinstance(branch, str)
        or len(branch) > 240
        or re.fullmatch(patterns[owner_kind], branch) is None
    ):
        raise InteropError("task lease resource branch is invalid")
    if state not in RESOURCE_STATES:
        raise InteropError("task lease resource state is invalid")
    return {
        "kind": str(kind),
        "path": _resource_path(value.get("path")),
        "branch": branch,
        "state": str(state),
    }


def validate_lease(value: dict[str, object], name: str) -> dict[str, object]:
    required = {
        "schema",
        "kind",
        "state",
        "owner_kind",
        "name",
        "branch",
        "worktree",
        "scope",
        "common_dir",
        "workspace",
        "run_id",
        "task_scope",
        "initial_head",
        "promoted_head",
        "promotion_heads",
        "token",
        "resources",
    }
    if value.get("schema") in {1, 2, 3, 4}:
        raise InteropError(
            "WORKFLOW_UPGRADE_REQUIRED: unfinished legacy lease schema is unsupported"
        )
    if set(value) != required or value.get("schema") != LEASE_SCHEMA:
        raise InteropError("task lease fields or schema are invalid")
    if value.get("kind") != LEASE_KIND or value.get("name") != name:
        raise InteropError("task lease identity is invalid")
    state = value.get("state")
    if state not in LEASE_RECORD_STATES:
        raise InteropError("task lease state is invalid")
    owner_kind = value.get("owner_kind")
    if owner_kind not in OWNER_KINDS:
        raise InteropError("task lease owner kind is invalid")
    branch = value.get("branch")
    if not isinstance(branch, str) or branch != _outer_branch(name):
        raise InteropError("task lease branch is invalid")
    scope = _safe_scope(value.get("scope"), "task lease outer scope")
    task_scope = _safe_scope(value.get("task_scope"), "task lease task scope")
    resources_value = value.get("resources")
    if not isinstance(resources_value, list):
        raise InteropError("task lease resources are invalid")
    resources = [_validate_resource(item, str(owner_kind)) for item in resources_value]
    identities = {(item["path"], item["branch"]) for item in resources}
    if len(identities) != len(resources):
        raise InteropError("task lease resources repeat")
    promoted = value.get("promoted_head")
    if promoted is not None:
        _sha(promoted, "task lease promoted head")
    promotion_heads_value = value.get("promotion_heads")
    if not isinstance(promotion_heads_value, list) or not promotion_heads_value:
        raise InteropError("task lease promotion history is invalid")
    promotion_heads = [
        _sha(item, "task lease promotion history head")
        for item in promotion_heads_value
    ]
    initial_head = _sha(value.get("initial_head"), "task lease initial head")
    if promotion_heads[0] != initial_head or (
        (promoted is None and promotion_heads != [initial_head])
        or (promoted is not None and promotion_heads[-1] != promoted)
    ):
        raise InteropError("task lease promotion history is inconsistent")
    if state == "released" and (
        promoted is None or any(item["state"] != "absent" for item in resources)
    ):
        raise InteropError(
            "released task lease requires a promoted head and absent resources"
        )
    return {
        **value,
        "worktree": _absolute(value.get("worktree"), "task lease worktree"),
        "common_dir": _absolute(value.get("common_dir"), "task lease common directory"),
        "workspace": _absolute(value.get("workspace"), "task lease workspace"),
        "scope": scope,
        "task_scope": task_scope,
        "run_id": _run_id(value.get("run_id")),
        "initial_head": initial_head,
        "token": _token(value.get("token")),
        "promotion_heads": promotion_heads,
        "resources": resources,
    }


def load_lease(primary: Path, name: str) -> dict[str, object] | None:
    value = _load_json(lease_path(primary, name), "task lease")
    return validate_lease(value, name) if value is not None else None


def validate_lease_removal(value: dict[str, object], name: str) -> dict[str, object]:
    if set(value) != {"schema", "kind", "name", "receipt"} or (
        value.get("schema") != LEASE_REMOVAL_SCHEMA
        or value.get("kind") != LEASE_REMOVAL_KIND
        or value.get("name") != name
    ):
        raise InteropError("task lease removal intent is invalid")
    receipt_value = value.get("receipt")
    if not isinstance(receipt_value, dict):
        raise InteropError("task lease removal receipt is invalid")
    receipt = validate_lease(receipt_value, name)
    if receipt["state"] != "released":
        raise InteropError("task lease removal requires a released receipt")
    return {**value, "receipt": receipt}


def load_lease_removal(primary: Path, name: str) -> dict[str, object] | None:
    value = _load_json(lease_removal_path(primary, name), "task lease removal")
    return validate_lease_removal(value, name) if value is not None else None


def prepare_lease_removal(
    primary: Path, name: str, receipt: dict[str, object]
) -> dict[str, object]:
    validated = validate_lease(receipt, name)
    if validated["state"] != "released":
        raise InteropError("task lease removal requires a released receipt")
    existing = load_lease_removal(primary, name)
    if existing is not None:
        if existing["receipt"] != validated:
            raise InteropError("task lease removal receipt changed")
        return existing
    value: dict[str, object] = {
        "schema": LEASE_REMOVAL_SCHEMA,
        "kind": LEASE_REMOVAL_KIND,
        "name": name,
        "receipt": validated,
    }
    directory = _root(primary, create=True) / "lease-removals"
    _private_dir(directory)
    _atomic_json(directory / f"{name}.json", value)
    return value


def delete_lease_removal(
    primary: Path, name: str, *, expected_receipt: dict[str, object]
) -> None:
    intent = load_lease_removal(primary, name)
    if intent is None:
        return
    if intent["receipt"] != expected_receipt:
        raise InteropError("task lease removal receipt changed")
    try:
        path = lease_removal_path(primary, name)
        path.unlink()
        fsync_directory(path.parent)
    except OSError as error:
        raise InteropError("could not remove task lease removal intent") from error


def lifecycle_lease(
    primary: Path, name: str, *, allow_external_transition: bool = False
) -> dict[str, object] | None:
    """Reconcile manifest lease participation with the authoritative record."""

    if load_lease_removal(primary, name) is not None:
        raise InteropError(
            "outer worktree removal is in progress; repeat $worktree remove"
        )

    try:
        manifest = load_manifest(primary, name, required=False)
    except StateError as error:
        raise InteropError(str(error)) from error
    lease = load_lease(primary, name)
    if manifest is None:
        if lease is None:
            return None
        raise InteropError("task lease exists without its ownership manifest")
    if manifest.lease_state == "none":
        if lease is None:
            return None
        if lease["state"] == "active":
            return lease
        raise InteropError("released task lease is missing manifest participation")
    if lease is None:
        raise InteropError("participating task lease is missing")
    if (
        lease["owner_kind"] != manifest.lease_owner
        or lease["token"] != manifest.lease_token
    ):
        raise InteropError("task lease disagrees with its ownership manifest")
    if (
        lease["branch"] != manifest.branch
        or lease["worktree"] != manifest.worktree
        or lease["scope"] != manifest.scope
    ):
        raise InteropError("task lease outer identity disagrees with its manifest")
    if lease["state"] != manifest.lease_state:
        if not (
            allow_external_transition
            and manifest.lease_state in {"active", "aggregation-ready"}
            and lease["state"] in {"active", "aggregation-ready", "released"}
        ):
            raise InteropError("task lease disagrees with its ownership manifest")
    return lease


def all_leases(primary: Path) -> list[dict[str, object]]:
    directory = _root(primary) / "leases"
    _private_dir(directory, create=False)
    leases: dict[str, dict[str, object]] = {}
    if directory.exists():
        for path in sorted(directory.glob("*.json")):
            value = load_lease(primary, path.stem)
            if value is not None:
                leases[path.stem] = value
    removals = _root(primary) / "lease-removals"
    _private_dir(removals, create=False)
    if removals.exists():
        for path in sorted(removals.glob("*.json")):
            intent = load_lease_removal(primary, path.stem)
            if intent is None:
                continue
            receipt = intent["receipt"]
            existing = leases.get(path.stem)
            if existing is not None and existing != receipt:
                raise InteropError("task lease disagrees with its removal intent")
            leases[path.stem] = receipt
    return [leases[name] for name in sorted(leases)]


def validate_preparation(value: dict[str, object], name: str) -> dict[str, object]:
    required = {
        "schema",
        "kind",
        "name",
        "branch",
        "worktree",
        "source_branch",
        "source_ref",
        "source_head",
        "child_head",
        "commit_order",
        "commits",
        "token",
    }
    if (
        set(value) != required
        or value.get("schema") != PREPARATION_SCHEMA
        or value.get("kind") != PREPARATION_KIND
        or value.get("name") != name
        or value.get("branch") != _outer_branch(name)
    ):
        raise InteropError("integration preparation fields or identity are invalid")
    source_branch = value.get("source_branch")
    if (
        not isinstance(source_branch, str)
        or not source_branch
        or value.get("source_ref") != f"refs/heads/{source_branch}"
    ):
        raise InteropError("integration preparation source identity is invalid")
    order = value.get("commit_order")
    if (
        not isinstance(order, list)
        or not order
        or any(target not in PREPARATION_TARGETS for target in order)
        or len(order) != len(set(order))
        or order not in (["child"], ["source"], ["child", "source"])
    ):
        raise InteropError("integration preparation commit order is invalid")
    commits = value.get("commits")
    if not isinstance(commits, list) or len(commits) > len(order):
        raise InteropError("integration preparation commits are invalid")
    normalized_commits: list[dict[str, object]] = []
    initial_heads = {
        "child": _sha(value.get("child_head"), "preparation child head"),
        "source": _sha(value.get("source_head"), "preparation source head"),
    }
    for index, commit in enumerate(commits):
        if (
            not isinstance(commit, dict)
            or set(commit)
            != {
                "target",
                "before_head",
                "after_head",
                "reviewed_tree",
                "commit_tree",
                "status",
            }
            or commit.get("target") != order[index]
            or commit.get("target") not in PREPARATION_TARGETS
            or commit.get("before_head") != initial_heads[str(commit.get("target"))]
            or commit.get("status") not in PREPARATION_COMMIT_STATES
        ):
            raise InteropError("integration preparation commit record is invalid")
        normalized_commits.append(
            {
                **commit,
                "before_head": _sha(
                    commit.get("before_head"), "preparation commit base"
                ),
                "after_head": _sha(commit.get("after_head"), "preparation commit head"),
                "reviewed_tree": _sha(
                    commit.get("reviewed_tree"), "preparation reviewed tree"
                ),
                "commit_tree": _sha(
                    commit.get("commit_tree"), "preparation commit tree"
                ),
            }
        )
    return {
        **value,
        "worktree": _absolute(
            value.get("worktree"), "integration preparation child worktree"
        ),
        "source_head": initial_heads["source"],
        "child_head": initial_heads["child"],
        "commit_order": list(order),
        "commits": normalized_commits,
        "token": _token(value.get("token"), "integration preparation token"),
    }


def load_preparation(primary: Path, name: str) -> dict[str, object] | None:
    value = _load_json(preparation_path(primary, name), "integration preparation")
    return validate_preparation(value, name) if value is not None else None


def active_preparations(primary: Path) -> list[dict[str, object]]:
    directory = _root(primary) / "integration-preparations"
    _private_dir(directory, create=False)
    if not directory.exists():
        return []
    preparations: list[dict[str, object]] = []
    for path in sorted(directory.glob("*.json")):
        value = load_preparation(primary, path.stem)
        if value is not None:
            preparations.append(value)
    return preparations


def _delete_preparation(primary: Path, name: str) -> None:
    path = preparation_path(primary, name)
    try:
        path.unlink()
        fsync_directory(path.parent)
    except FileNotFoundError:
        return
    except OSError as error:
        raise InteropError("could not remove integration preparation") from error


def begin_integration_preparation(
    primary: Path,
    *,
    name: str,
    branch: str,
    worktree: Path,
    source_branch: str,
    source_ref: str,
    source_head: str,
    child_head: str,
    commit_order: list[str],
    preparation_token: str | None,
) -> dict[str, object]:
    """Claim one source and child before a delegated integration commit."""

    with interop_lock(primary):
        lease = lifecycle_lease(primary, name)
        if lease is not None and lease["state"] != "released":
            raise InteropError(
                "a nested coordinator still owns the outer worktree; commit preparation is blocked"
            )
        if lease is not None and "child" in commit_order:
            raise InteropError(
                "nested workflow participation binds the child to an exact head"
            )
        if load_reservation(primary, name) is not None:
            raise InteropError("the integration already has a durable reservation")
        expected = {
            "branch": branch,
            "worktree": str(worktree.resolve()),
            "source_branch": source_branch,
            "source_ref": source_ref,
            "source_head": _sha(source_head, "preparation source head"),
            "child_head": _sha(child_head, "preparation child head"),
            "commit_order": list(commit_order),
        }
        existing = load_preparation(primary, name)
        if existing is not None:
            if preparation_token is None or existing["token"] != _token(
                preparation_token, "integration preparation token"
            ):
                raise InteropError("integration preparation token does not match")
            if any(existing.get(key) != value for key, value in expected.items()):
                raise InteropError("integration preparation identity changed")
            return {**existing, "status": "resumed"}
        if preparation_token is not None:
            raise InteropError("integration preparation no longer exists")
        for reservation in active_reservations(primary):
            if reservation["source_ref"] == source_ref:
                raise InteropError(
                    "another managed child has an active integration into this source branch"
                )
        for preparation in active_preparations(primary):
            if preparation["source_ref"] == source_ref:
                raise InteropError(
                    "another managed child is preparing commits for this source branch"
                )
        preparation: dict[str, object] = {
            "schema": PREPARATION_SCHEMA,
            "kind": PREPARATION_KIND,
            "name": name,
            **expected,
            "commits": [],
            "token": secrets.token_hex(16),
        }
        validated = validate_preparation(preparation, name)
        _atomic_json(preparation_path(primary, name), validated)
        return {**validated, "status": "acquired"}


def record_integration_preparation_commit(
    primary: Path,
    *,
    name: str,
    preparation_token: str,
    target: str,
    before_head: str,
    after_head: str,
    reviewed_tree: str,
    commit_tree: str,
) -> dict[str, object]:
    with interop_lock(primary):
        preparation = load_preparation(primary, name)
        if preparation is None or preparation["token"] != _token(
            preparation_token, "integration preparation token"
        ):
            raise InteropError("integration preparation token does not match")
        commits = list(preparation["commits"])
        order = list(preparation["commit_order"])
        if len(commits) >= len(order) or target != order[len(commits)]:
            raise InteropError("integration preparation commit order changed")
        expected_before = preparation[f"{target}_head"]
        if before_head != expected_before:
            raise InteropError("integration preparation commit base changed")
        commit = {
            "target": target,
            "before_head": _sha(before_head, "preparation commit base"),
            "after_head": _sha(after_head, "preparation commit head"),
            "reviewed_tree": _sha(reviewed_tree, "preparation reviewed tree"),
            "commit_tree": _sha(commit_tree, "preparation commit tree"),
            "status": (
                "verified" if reviewed_tree == commit_tree else "review-required"
            ),
        }
        updated = validate_preparation(
            {**preparation, "commits": [*commits, commit]}, name
        )
        _atomic_json(preparation_path(primary, name), updated)
        return updated


def approve_integration_preparation_commit(
    primary: Path,
    *,
    name: str,
    preparation_token: str,
    target: str,
    commit_head: str,
    commit_tree: str,
) -> dict[str, object]:
    with interop_lock(primary):
        preparation = load_preparation(primary, name)
        if preparation is None or preparation["token"] != _token(
            preparation_token, "integration preparation token"
        ):
            raise InteropError("integration preparation token does not match")
        commits = [dict(value) for value in preparation["commits"]]
        if not commits:
            raise InteropError("integration preparation has no commit to review")
        commit = commits[-1]
        if (
            commit["target"] != target
            or commit["after_head"] != _sha(commit_head, "preparation commit head")
            or commit["commit_tree"] != _sha(commit_tree, "preparation commit tree")
            or commit["status"] != "review-required"
        ):
            raise InteropError("integration preparation review identity changed")
        commit["reviewed_tree"] = commit_tree
        commit["status"] = "verified"
        updated = validate_preparation({**preparation, "commits": commits}, name)
        _atomic_json(preparation_path(primary, name), updated)
        return updated


def abort_integration_preparation(
    primary: Path, *, name: str, preparation_token: str
) -> dict[str, object]:
    with interop_lock(primary):
        preparation = load_preparation(primary, name)
        if preparation is None:
            return {"status": "already-absent", "name": name}
        if preparation["token"] != _token(
            preparation_token, "integration preparation token"
        ):
            raise InteropError("integration preparation token does not match")
        if load_reservation(primary, name) is not None:
            raise InteropError("integration reservation already exists")
        _delete_preparation(primary, name)
        return {"status": "aborted", "name": name}


def validate_reservation(value: dict[str, object], name: str) -> dict[str, object]:
    if value.get("schema") in {1, 2, 3}:
        raise InteropError(
            "WORKFLOW_UPGRADE_REQUIRED: unfinished publication reservation is unsupported"
        )
    if (
        set(value)
        != {
            "schema",
            "name",
            "branch",
            "worktree",
            "source_branch",
            "source_ref",
            "source_head",
            "child_head",
            "integration_branch",
            "integration_worktree",
            "integration_head",
            "commit_tree",
            "commit_message_sha256",
            "state",
            "token",
        }
        or value.get("schema") != RESERVATION_SCHEMA
    ):
        raise InteropError("integration reservation fields or schema are invalid")
    if value.get("name") != name or value.get("branch") != _outer_branch(name):
        raise InteropError("integration reservation identity is invalid")
    source_branch = value.get("source_branch")
    if (
        not isinstance(source_branch, str)
        or not source_branch
        or value.get("source_ref") != f"refs/heads/{source_branch}"
    ):
        raise InteropError("integration reservation source identity is invalid")
    integration_branch = value.get("integration_branch")
    if (
        not isinstance(integration_branch, str)
        or integration_branch != f"codex/worktree-integrate/{name}"
    ):
        raise InteropError("integration reservation branch is invalid")
    state = value.get("state")
    if state not in INTEGRATION_STATES:
        raise InteropError("integration reservation state is invalid")
    integration_head = value.get("integration_head")
    if state in {"committing", "ready"}:
        _sha(value.get("commit_tree"), "integration commit tree")
        if not re.fullmatch(r"[0-9a-f]{64}", str(value.get("commit_message_sha256"))):
            raise InteropError("integration commit message digest is invalid")
    elif value.get("commit_tree") is not None or value.get("commit_message_sha256") is not None:
        raise InteropError("unprepared integration reservation has commit intent")
    if state == "ready":
        _sha(integration_head, "integration candidate head")
    elif integration_head is not None:
        raise InteropError("unfinished integration reservation has a candidate head")
    return {
        **value,
        "worktree": _absolute(value.get("worktree"), "integration child worktree"),
        "source_head": _sha(value.get("source_head"), "integration source head"),
        "child_head": _sha(value.get("child_head"), "integration child head"),
        "integration_worktree": _absolute(
            value.get("integration_worktree"), "integration candidate worktree"
        ),
        "token": _token(value.get("token"), "integration reservation token"),
    }


def load_reservation(primary: Path, name: str) -> dict[str, object] | None:
    value = _load_json(reservation_path(primary, name), "integration reservation")
    return validate_reservation(value, name) if value is not None else None


def active_reservations(primary: Path) -> list[dict[str, object]]:
    directory = _root(primary) / "reservations"
    _private_dir(directory, create=False)
    if not directory.exists():
        return []
    reservations: list[dict[str, object]] = []
    for path in sorted(directory.glob("*.json")):
        value = load_reservation(primary, path.stem)
        if value is not None:
            reservations.append(value)
    return reservations


def assert_idle(primary: Path, name: str) -> None:
    lease = lifecycle_lease(primary, name)
    if lease is not None and lease["state"] != "released":
        raise InteropError(
            f"{lease['owner_kind']} still owns the outer worktree; repeat its managed "
            "run until final cleanup and final gates release the lease"
        )
    reservation = load_reservation(primary, name)
    if reservation is not None:
        raise InteropError(
            "a prior worktree integration must be repeated to reconcile its "
            "durable reservation"
        )
    if load_preparation(primary, name) is not None:
        raise InteropError(
            "a prior integration commit preparation must be resumed or aborted"
        )


def acquire_task_lease_unlocked(
    primary: Path,
    *,
    name: str,
    branch: str,
    worktree: Path,
    scope: str,
    common_dir: Path,
    workspace: Path,
    run_id: str,
    task_scope: str,
    initial_head: str,
    owner_kind: str,
) -> dict[str, object]:
    """Acquire a task lease while the caller holds ``interop_lock``."""

    if owner_kind not in OWNER_KINDS:
        raise InteropError("task lease owner kind is invalid")
    try:
        manifest = load_manifest(primary, name)
    except StateError as error:
        raise InteropError(str(error)) from error
    assert manifest is not None
    if load_preparation(primary, name) is not None:
        raise InteropError(
            "the outer worktree has an active integration commit preparation"
        )
    if load_reservation(primary, name) is not None:
        raise InteropError("the outer worktree has an active integration reservation")
    expected = {
        "owner_kind": owner_kind,
        "name": name,
        "branch": branch,
        "worktree": str(worktree.resolve()),
        "scope": scope,
        "common_dir": str(common_dir.resolve()),
        "workspace": str(workspace.resolve()),
        "run_id": run_id,
        "task_scope": task_scope,
        "initial_head": initial_head,
    }
    existing = load_lease(primary, name)
    if manifest.lease_state in {"active", "aggregation-ready", "released"} and existing is None:
        raise InteropError("participating task lease is missing")
    if existing is not None:
        if manifest.lease_state == "active" and (
            manifest.lease_owner != existing["owner_kind"]
            or manifest.lease_token != existing["token"]
        ):
            raise InteropError("task lease disagrees with its ownership manifest")
        if existing["state"] != "active":
            raise InteropError(
                "the outer worktree has a terminal released lease receipt; "
                "remove it before starting another nested coordinator"
            )
        if any(existing.get(key) != value for key, value in expected.items()):
            raise InteropError("the outer worktree is leased by a different task run")
        return {**existing, "status": "resumed"}
    lease: dict[str, object] = {
        "schema": LEASE_SCHEMA,
        "kind": LEASE_KIND,
        "state": "active",
        **expected,
        "promoted_head": None,
        "promotion_heads": [initial_head],
        "token": secrets.token_hex(16),
        "resources": [],
    }
    validate_lease(lease, name)
    _atomic_json(lease_path(primary, name), lease)
    return {**lease, "status": "acquired"}


def acquire_task_lease(
    primary: Path,
    *,
    name: str,
    branch: str,
    worktree: Path,
    scope: str,
    common_dir: Path,
    workspace: Path,
    run_id: str,
    task_scope: str,
    initial_head: str,
    owner_kind: str,
) -> dict[str, object]:
    with interop_lock(primary):
        return acquire_task_lease_unlocked(
            primary,
            name=name,
            branch=branch,
            worktree=worktree,
            scope=scope,
            common_dir=common_dir,
            workspace=workspace,
            run_id=run_id,
            task_scope=task_scope,
            initial_head=initial_head,
            owner_kind=owner_kind,
        )


def rollback_task_lease_acquisition_unlocked(
    primary: Path, *, name: str, token: str
) -> dict[str, object]:
    """Remove an unused lease while the caller holds ``interop_lock``."""

    lease = load_lease(primary, name)
    if lease is None:
        return {"status": "already-absent", "name": name}
    if lease["token"] != _token(token):
        raise InteropError("task lease rollback token does not match")
    manifest = load_manifest(primary, name)
    assert manifest is not None
    if (
        lease["state"] != "active"
        or lease["promoted_head"] is not None
        or lease["promotion_heads"] != [lease["initial_head"]]
        or lease["resources"]
        or manifest.lease_state != "none"
    ):
        raise InteropError("task lease is no longer safe to roll back")
    path = lease_path(primary, name)
    try:
        path.unlink()
        fsync_directory(path.parent)
    except OSError as error:
        raise InteropError(f"could not roll back task lease: {path}") from error
    return {"status": "rolled-back", "name": name}


def rollback_task_lease_acquisition(
    primary: Path, *, name: str, token: str
) -> dict[str, object]:
    """Remove only an unused lease whose post-acquisition Git check failed."""

    with interop_lock(primary):
        return rollback_task_lease_acquisition_unlocked(primary, name=name, token=token)


def inspect_task_lease(
    primary: Path, *, name: str, token: str, owner_kind: str
) -> dict[str, object]:
    """Return one exact validated lease without mutating or reacquiring it."""

    with interop_lock(primary):
        lease = lifecycle_lease(primary, name, allow_external_transition=True)
        if lease is None:
            raise InteropError("task lease is missing")
        if lease["token"] != _token(token) or lease["owner_kind"] != owner_kind:
            raise InteropError("task lease identity does not match durable state")
        return lease


def update_task_lease(
    primary: Path,
    *,
    name: str,
    token: str,
    owner_kind: str,
    promoted_head: str | None = None,
    expected_previous_head: str | None = None,
    resource: dict[str, str] | None = None,
) -> dict[str, object]:
    with interop_lock(primary):
        lease = lifecycle_lease(primary, name)
        if (
            lease is None
            or lease["token"] != _token(token)
            or lease["owner_kind"] != owner_kind
        ):
            raise InteropError("task lease token does not match active state")
        if lease["state"] != "active":
            raise InteropError("released task lease cannot be updated")
        updated = dict(lease)
        if promoted_head is not None:
            promoted = _sha(promoted_head, "task lease promoted head")
            if expected_previous_head is None:
                raise InteropError("task lease promotion requires its expected head")
            expected = _sha(expected_previous_head, "task lease expected previous head")
            existing_promoted = lease.get("promoted_head")
            history = list(lease["promotion_heads"])
            current = existing_promoted or lease["initial_head"]
            if existing_promoted == promoted:
                prior = history[-2] if len(history) > 1 else history[-1]
                if expected not in {prior, promoted}:
                    raise InteropError("task lease promotion compare-and-set failed")
            elif current != expected:
                raise InteropError("task lease promotion compare-and-set failed")
            elif promoted != expected:
                history.append(promoted)
            updated["promoted_head"] = promoted
            updated["promotion_heads"] = history
        if resource is not None:
            item = _validate_resource(resource, owner_kind)
            resources = [dict(value) for value in lease["resources"]]
            match = next(
                (
                    value
                    for value in resources
                    if value["path"] == item["path"]
                    and value["branch"] == item["branch"]
                ),
                None,
            )
            if match is None:
                if item["state"] != "planned":
                    raise InteropError("new task lease resources must start planned")
                resources.append(item)
            else:
                transitions = {
                    "planned": {"planned", "present", "absent"},
                    "present": {"present", "absent"},
                    "absent": {"absent"},
                }
                if (
                    item["kind"] != match["kind"]
                    or item["state"] not in transitions[match["state"]]
                ):
                    raise InteropError("task lease resource transition is invalid")
                match["state"] = item["state"]
            updated["resources"] = resources
        validate_lease(updated, name)
        _atomic_json(lease_path(primary, name), updated)
        return updated


def release_task_lease(
    primary: Path,
    *,
    name: str,
    token: str,
    owner_kind: str,
    observed_outer_head: str,
    registered_worktrees: set[Path],
    existing_branches: set[str],
) -> dict[str, object]:
    with interop_lock(primary):
        lease = load_lease(primary, name)
        if lease is None:
            raise InteropError("task lease is missing; release cannot be proven")
        if lease["token"] != _token(token) or lease["owner_kind"] != owner_kind:
            raise InteropError("task lease token does not match active state")
        promoted = lease.get("promoted_head")
        if promoted is None or observed_outer_head != promoted:
            raise InteropError("outer worktree is not at the leased promoted head")
        released = lease["state"] == "released"
        retained: list[str] = []
        resources = [dict(value) for value in lease["resources"]]
        for resource in resources:
            path = Path(resource["path"])
            branch = resource["branch"]
            if (
                path.resolve() in registered_worktrees
                or path.exists()
                or path.is_symlink()
                or branch in existing_branches
            ):
                retained.append(f"{path} ({branch})")
            else:
                resource["state"] = "absent"
        if retained:
            if not released:
                lease["resources"] = resources
                _atomic_json(lease_path(primary, name), lease)
            raise InteropError(
                "task lease retains internal resources: " + ", ".join(retained)
            )
        if released:
            return {**lease, "status": "already-released"}
        lease["resources"] = resources
        lease["state"] = "released"
        validate_lease(lease, name)
        _atomic_json(lease_path(primary, name), lease)
        return {**lease, "status": "released"}


def retire_released_task_lease(
    primary: Path, *, name: str, token: str
) -> dict[str, object]:
    """Remove one archived lane lease after its immutable receipt is persisted."""

    with interop_lock(primary):
        lease = load_lease(primary, name)
        if lease is None:
            return {"status": "already-absent", "name": name}
        if lease["token"] != _token(token):
            raise InteropError("released task lease token does not match")
        if lease["state"] != "released" or any(
            resource["state"] != "absent" for resource in lease["resources"]
        ):
            raise InteropError("only a fully released task lane lease can be retired")
        path = lease_path(primary, name)
        try:
            path.unlink()
            fsync_directory(path.parent)
        except OSError as error:
            raise InteropError(f"could not retire task lane lease: {path}") from error
        return {"status": "retired", "name": name}


def validate_released_resources(
    lease: dict[str, object],
    *,
    registered_worktrees: set[Path],
    existing_branches: set[str],
) -> dict[str, object]:
    """Validate a terminal receipt and prove every private resource absent."""

    if lease["state"] != "released":
        raise InteropError("active task lease cannot be removed")
    return validate_absent_resources(lease, registered_worktrees=registered_worktrees,
                                     existing_branches=existing_branches)


def validate_absent_resources(lease, *, registered_worktrees, existing_branches):
    """Prove resource absence without changing or impersonating a lease state."""
    retained = [
        f"{resource['path']} ({resource['branch']})"
        for resource in lease["resources"]
        if (
            Path(str(resource["path"])).resolve() in registered_worktrees
            or Path(str(resource["path"])).exists()
            or Path(str(resource["path"])).is_symlink()
            or resource["branch"] in existing_branches
        )
    ]
    if retained:
        raise InteropError(
            "released task lease resources reappeared: " + ", ".join(retained)
        )
    return lease


def validate_released_lease_resources(
    primary: Path,
    name: str,
    *,
    registered_worktrees: set[Path],
    existing_branches: set[str],
) -> dict[str, object] | None:
    lease = load_lease(primary, name)
    if lease is None:
        return None
    return validate_released_resources(
        lease,
        registered_worktrees=registered_worktrees,
        existing_branches=existing_branches,
    )


def delete_released_lease(
    primary: Path,
    name: str,
    *,
    registered_worktrees: set[Path],
    existing_branches: set[str],
    expected_lease: dict[str, object] | None = None,
) -> None:
    """Delete only a fully revalidated terminal receipt during outer removal."""

    lease = validate_released_lease_resources(
        primary,
        name,
        registered_worktrees=registered_worktrees,
        existing_branches=existing_branches,
    )
    if lease is None:
        return
    if expected_lease is not None and lease != expected_lease:
        raise InteropError("released task lease changed before receipt deletion")
    path = lease_path(primary, name)
    try:
        path.unlink()
        fsync_directory(path.parent)
    except OSError as error:
        raise InteropError(f"could not remove released task lease: {path}") from error


def begin_integration(
    primary: Path,
    *,
    name: str,
    branch: str,
    worktree: Path,
    source_branch: str,
    source_ref: str,
    source_head: str,
    child_head: str,
    integration_branch: str,
    integration_worktree: Path,
    preparation_token: str | None = None,
    automatic_run: Path | None = None,
) -> dict[str, object]:
    with interop_lock(primary):
        lease = lifecycle_lease(primary, name)
        if automatic_run is not None:
            from workflow_automatic import validate_capability
            validate_capability(automatic_run, primary, name, lease)
        elif lease is not None and lease["state"] != "released":
            raise InteropError("a nested coordinator still owns the outer worktree; integration is blocked")
        preparation = load_preparation(primary, name)
        if preparation is None and preparation_token is not None:
            raise InteropError("integration preparation no longer exists")
        if preparation is not None:
            if preparation_token is None or preparation["token"] != _token(
                preparation_token, "integration preparation token"
            ):
                raise InteropError("integration preparation token does not match")
            expected_preparation = {
                "branch": branch,
                "worktree": str(worktree.resolve()),
                "source_branch": source_branch,
                "source_ref": source_ref,
            }
            if any(
                preparation.get(key) != value
                for key, value in expected_preparation.items()
            ):
                raise InteropError("integration preparation identity changed")
            commits = list(preparation["commits"])
            if len(commits) != len(preparation["commit_order"]) or any(
                commit["status"] != "verified" for commit in commits
            ):
                raise InteropError("integration preparation is not fully verified")
            committed_heads = {
                str(commit["target"]): str(commit["after_head"]) for commit in commits
            }
            expected_source = committed_heads.get(
                "source", str(preparation["source_head"])
            )
            expected_child = committed_heads.get(
                "child", str(preparation["child_head"])
            )
            if source_head != expected_source or child_head != expected_child:
                raise InteropError("integration preparation heads changed")
        for other in active_preparations(primary):
            if other["name"] != name and other["source_ref"] == source_ref:
                raise InteropError(
                    "another managed child is preparing commits for this source branch"
                )
        existing = load_reservation(primary, name)
        if existing is not None:
            expected = {
                "branch": branch,
                "worktree": str(worktree.resolve()),
                "source_branch": source_branch,
                "source_ref": source_ref,
                "source_head": source_head,
                "child_head": child_head,
                "integration_branch": integration_branch,
                "integration_worktree": str(integration_worktree.resolve()),
            }
            if any(existing.get(key) != value for key, value in expected.items()):
                raise InteropError(
                    "the worktree integration identity changed before resume"
                )
            if preparation is not None:
                _delete_preparation(primary, name)
            return {**existing, "status": "resumed"}
        for reservation in active_reservations(primary):
            if automatic_run is None and reservation["source_ref"] == source_ref:
                raise InteropError(
                    "another managed child has an active integration into this source branch"
                )
        reservation: dict[str, object] = {
            "schema": RESERVATION_SCHEMA,
            "name": name,
            "branch": branch,
            "worktree": str(worktree.resolve()),
            "source_branch": source_branch,
            "source_ref": source_ref,
            "source_head": _sha(source_head, "integration source head"),
            "child_head": _sha(child_head, "integration child head"),
            "integration_branch": integration_branch,
            "integration_worktree": str(integration_worktree.resolve()),
            "integration_head": None,
            "commit_tree": None,
            "commit_message_sha256": None,
            "state": "planned",
            "token": secrets.token_hex(16),
        }
        validate_reservation(reservation, name)
        _atomic_json(reservation_path(primary, name), reservation)
        if preparation is not None:
            _delete_preparation(primary, name)
        return {**reservation, "status": "acquired"}


def update_integration(
    primary: Path,
    *,
    name: str,
    reservation_id: str,
    state: str,
    integration_head: str | None = None,
    commit_tree: str | None = None,
    commit_message_sha256: str | None = None,
) -> dict[str, object]:
    with interop_lock(primary):
        reservation = load_reservation(primary, name)
        if reservation is None or reservation["token"] != _token(reservation_id):
            raise InteropError("integration reservation token does not match")
        updated = dict(reservation)
        transitions = {
            "planned": {"present"},
            "present": {"present", "committing"},
            "committing": {"committing", "ready"},
            "ready": {"ready"},
        }
        if state not in transitions[str(reservation["state"])]:
            raise InteropError("integration reservation state transition is invalid")
        for key, proposed in (("commit_tree", commit_tree), ("commit_message_sha256", commit_message_sha256), ("integration_head", integration_head)):
            if proposed is not None:
                if reservation.get(key) not in {None, proposed}:
                    raise InteropError("integration commit intent is immutable")
                updated[key] = proposed
        updated["state"] = state
        validate_reservation(updated, name)
        _atomic_json(reservation_path(primary, name), updated)
        return updated


def end_integration(
    primary: Path, *, name: str, reservation_id: str
) -> dict[str, object]:
    with interop_lock(primary):
        reservation = load_reservation(primary, name)
        if reservation is None:
            return {"status": "already-released", "name": name}
        if reservation["token"] != _token(reservation_id):
            raise InteropError("integration reservation token does not match")
        path = reservation_path(primary, name)
        try:
            path.unlink()
            fsync_directory(path.parent)
        except OSError as error:
            raise InteropError(
                f"could not remove integration reservation: {path}"
            ) from error
        return {"status": "released", "name": name}
