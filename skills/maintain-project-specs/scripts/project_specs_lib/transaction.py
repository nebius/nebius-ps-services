"""Locked, failure-atomic compare-and-swap publication for one spec pair."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
from contextlib import contextmanager
from typing import Any

from .contracts import (
    MAX_SPEC_BYTES,
    ProjectSpecError,
    digest,
    inspect_pair_bytes,
    project_identity,
    stable_json,
    load_project_config,
    _read_file,
)
from .lifecycle import _outside_git, _secure_directory, codex_home


OPERATION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _state_root(project: Path, git_root: Path) -> Path:
    workspace = f"{git_root.name}-{hashlib.sha256(str(git_root).encode()).hexdigest()[:12]}"
    scope = hashlib.sha256(str(project).encode()).hexdigest()[:16]
    root = codex_home() / "project-specs" / workspace / "transactions" / scope
    _outside_git(root, git_root, "project spec transaction state")
    _secure_directory(root)
    return root


def _lock_root(project: Path, git_root: Path) -> Path:
    root = codex_home() / "project-specs" / "publication-locks" / hashlib.sha256(str(project).encode()).hexdigest()
    _outside_git(root, git_root, "project spec lock")
    _outside_git(root, project, "project spec lock")
    _secure_directory(root)
    return root


def _acquire_lock(root: Path, *, shared: bool = False) -> int:
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(root / ".publication.lock", flags, 0o600)
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or (hasattr(os, "getuid") and metadata.st_uid != os.getuid())
        ):
            raise ProjectSpecError("UNSAFE_SPEC", "publication lock is unsafe")
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
    except Exception:
        os.close(descriptor)
        raise
    return descriptor


@contextmanager
def spec_pair_lock(project: Path, git_root: Path, *, shared: bool = False):
    """Serialize owner-aware readers and writers for one selected project."""

    descriptor = _acquire_lock(_lock_root(project, git_root), shared=shared)
    try:
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def read_spec_publication(project_root: Path, operation_id: str) -> dict[str, Any]:
    """Read an owner journal and verify its completed canonical pair, never a caller receipt."""
    if not isinstance(operation_id, str) or OPERATION_RE.fullmatch(operation_id) is None:
        raise ProjectSpecError("SPEC_TRANSACTION_INVALID", "operation ID is invalid")
    project, git_root, scope, _head = project_identity(project_root)
    with spec_pair_lock(project, git_root, shared=True):
        raw, _ = _read_file(_state_root(project, git_root) / f"{operation_id}.json",
                            "transaction journal", max_bytes=16 * 1024)
        try:
            receipt = json.loads(raw)
        except (ValueError, TypeError) as error:
            raise ProjectSpecError("SPEC_TRANSACTION_INVALID", "publication journal is invalid") from error
        if (not isinstance(receipt, dict) or stable_json(receipt) != raw
                or set(receipt) != {"schema", "operation_id", "project_scope", "git_head",
                                    "before", "after", "contract_status", "workflow_identity"}
                or receipt.get("schema") != "maintain-project-specs.transaction.v1"
                or receipt.get("operation_id") != operation_id or receipt.get("project_scope") != scope
                or receipt.get("contract_status") != "current"
                or re.fullmatch(r"[0-9a-f]{40,64}", str(receipt.get("git_head"))) is None):
            raise ProjectSpecError("SPEC_TRANSACTION_INVALID", "publication journal identity is invalid")
        for field in ("before", "after"):
            values = receipt[field]
            if (not isinstance(values, dict) or set(values) != {"requirements", "design"}
                    or any(re.fullmatch(r"[0-9a-f]{64}", str(value)) is None for value in values.values())):
                raise ProjectSpecError("SPEC_TRANSACTION_INVALID", "publication digests are invalid")
        pair = {kind: _read_file(project / "docs" / f"{kind}.md", kind)[0]
                for kind in ("requirements", "design")}
        if ({kind: digest(value) for kind, value in pair.items()} != receipt["after"]
                or inspect_pair_bytes(pair["requirements"], pair["design"])["status"] != "current"):
            raise ProjectSpecError("SPEC_TRANSACTION_CONFLICT", "published canonical pair changed")
        return receipt


def _read_optional_at(directory: int, name: str, label: str) -> bytes | None:
    try:
        metadata = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or metadata.st_size > MAX_SPEC_BYTES
        or metadata.st_mode & 0o022
        or (hasattr(os, "getuid") and metadata.st_uid != os.getuid())
    ):
        raise ProjectSpecError("UNSAFE_SPEC", f"{label} path or mode is unsafe")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(name, flags, dir_fd=directory)
    try:
        opened = os.fstat(descriptor)
        if (
            (opened.st_dev, opened.st_ino) != (metadata.st_dev, metadata.st_ino)
            or not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or opened.st_size > MAX_SPEC_BYTES
            or opened.st_mode & 0o022
            or (hasattr(os, "getuid") and opened.st_uid != os.getuid())
        ):
            raise ProjectSpecError("UNSAFE_SPEC", f"{label} identity changed")
        value = bytearray()
        while len(value) <= MAX_SPEC_BYTES:
            chunk = os.read(descriptor, min(64 * 1024, MAX_SPEC_BYTES + 1 - len(value)))
            if not chunk:
                break
            value.extend(chunk)
        if len(value) > MAX_SPEC_BYTES:
            raise ProjectSpecError("UNSAFE_SPEC", f"{label} is too large")
        final = os.fstat(descriptor)
        if (
            final.st_size != len(value)
            or final.st_nlink != 1
            or (
                final.st_size,
                final.st_mtime_ns,
                final.st_ctime_ns,
            )
            != (
                opened.st_size,
                opened.st_mtime_ns,
                opened.st_ctime_ns,
            )
        ):
            raise ProjectSpecError("CONCURRENT_MODIFICATION", f"{label} changed while read")
        return bytes(value)
    finally:
        os.close(descriptor)


def _cas_digest(value: bytes | None) -> str:
    return "absent" if value is None else digest(value)


def _write_file_at(directory: int, name: str, value: bytes, mode: int) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(name, flags, mode, dir_fd=directory)
    try:
        os.fchmod(descriptor, mode)
        remaining = memoryview(value)
        while remaining:
            written = os.write(descriptor, remaining)
            if written <= 0:
                raise OSError("short write")
            remaining = remaining[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_file(path: Path, value: bytes, mode: int) -> None:
    directory = _open_directory(path.parent, "transaction state")
    try:
        _write_file_at(directory, path.name, value, mode)
        os.fsync(directory)
    finally:
        os.close(directory)


def _replace_at(
    directory: int, name: str, value: bytes, expected: bytes | None
) -> None:
    if _read_optional_at(directory, name, name) != expected:
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", f"{name} changed at publication boundary"
        )
    temporary = f".{name}.{secrets.token_hex(8)}"
    try:
        _write_file_at(directory, temporary, value, 0o644)
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def _restore_at(
    directory: int, name: str, original: bytes | None, expected_current: bytes
) -> None:
    if _read_optional_at(directory, name, name) != expected_current:
        raise ProjectSpecError(
            "SPEC_TRANSACTION_RECOVERY_REQUIRED",
            f"{name} changed before rollback",
        )
    if original is None:
        try:
            os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass
        os.fsync(directory)
    else:
        _replace_at(directory, name, original, expected_current)


def _open_directory(path: Path, label: str) -> int:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise ProjectSpecError("UNSAFE_SPEC", f"{label} directory is unsafe") from error
    metadata = os.fstat(descriptor)
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_mode & 0o022
        or (hasattr(os, "getuid") and metadata.st_uid != os.getuid())
    ):
        os.close(descriptor)
        raise ProjectSpecError("UNSAFE_SPEC", f"{label} directory is unsafe")
    return descriptor


def _open_child_directory(parent: int, name: str, label: str) -> int:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(name, flags, dir_fd=parent)
    except OSError as error:
        raise ProjectSpecError("UNSAFE_SPEC", f"{label} directory is unsafe") from error
    metadata = os.fstat(descriptor)
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_mode & 0o022
        or (hasattr(os, "getuid") and metadata.st_uid != os.getuid())
    ):
        os.close(descriptor)
        raise ProjectSpecError("UNSAFE_SPEC", f"{label} directory is unsafe")
    return descriptor


def _assert_directory_binding(path: Path, descriptor: int, label: str) -> None:
    try:
        current = path.lstat()
    except FileNotFoundError as error:
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", f"{label} directory was replaced"
        ) from error
    opened = os.fstat(descriptor)
    if (
        stat.S_ISLNK(current.st_mode)
        or not stat.S_ISDIR(current.st_mode)
        or current.st_mode & 0o022
        or (hasattr(os, "getuid") and current.st_uid != os.getuid())
        or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
    ):
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", f"{label} directory was replaced"
        )


def _assert_child_binding(
    parent: int, name: str, descriptor: int, label: str
) -> None:
    try:
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError as error:
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", f"{label} directory was replaced"
        ) from error
    opened = os.fstat(descriptor)
    if (
        stat.S_ISLNK(current.st_mode)
        or not stat.S_ISDIR(current.st_mode)
        or current.st_mode & 0o022
        or (hasattr(os, "getuid") and current.st_uid != os.getuid())
        or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
    ):
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", f"{label} directory was replaced"
        )


def _assert_publication_boundary(
    project: Path,
    project_descriptor: int,
    docs_descriptor: int,
    expected_head: str,
    expected_documents: dict[str, bytes | None],
    authority_check=lambda: None,
    identity_check=None,
) -> None:
    authority_check()
    _assert_directory_binding(project, project_descriptor, "project")
    _assert_child_binding(project_descriptor, "docs", docs_descriptor, "docs")
    try:
        if identity_check is not None:
            identity_check()
            current_head = expected_head
        else:
            current_head = project_identity(project)[3]
    except ProjectSpecError as error:
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", "project identity changed during publication"
        ) from error
    if current_head != expected_head:
        raise ProjectSpecError(
            "CONCURRENT_MODIFICATION", "Git HEAD changed during publication"
        )
    for kind, expected in expected_documents.items():
        if _read_optional_at(docs_descriptor, f"{kind}.md", kind) != expected:
            raise ProjectSpecError(
                "CONCURRENT_MODIFICATION", f"{kind} changed during publication"
            )


def _publish_spec_pair(
    project_root: Path,
    *,
    requirements_candidate: bytes,
    design_candidate: bytes,
    expected_git_head: str | None = None,
    expected_filesystem_basis: str | None = None,
    expected_requirements_sha256: str,
    expected_design_sha256: str,
    operation_id: str,
    _authority_check=lambda: None,
    _workflow_identity=None,
) -> dict[str, Any]:
    """Publish a validated pair iff its bound Git and document state is current."""

    if OPERATION_RE.fullmatch(operation_id) is None:
        raise ProjectSpecError("SPEC_TRANSACTION_INVALID", "operation ID is invalid")
    from .targets import resolve_target
    target = resolve_target(project_root)
    if target.kind == "git":
        if expected_filesystem_basis is not None or not isinstance(expected_git_head, str) or re.fullmatch(r"[0-9a-f]{40,64}", expected_git_head) is None:
            raise ProjectSpecError("SPEC_TRANSACTION_INVALID", "Git publication requires only expected Git HEAD")
        if target.head != expected_git_head:
            raise ProjectSpecError("CONCURRENT_MODIFICATION", "Git HEAD changed before publication")
    elif expected_git_head is not None or expected_filesystem_basis != target.basis:
        raise ProjectSpecError("CONCURRENT_MODIFICATION", "filesystem publication basis changed or was not supplied")
    if load_project_config(target.project, require_git=target.kind == "git")["mode"] == "disabled":
        raise ProjectSpecError("PROJECT_SPECS_DISABLED", "project specifications are disabled")
    for value in (expected_requirements_sha256, expected_design_sha256):
        if value != "absent" and re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ProjectSpecError(
                "SPEC_TRANSACTION_INVALID", "expected document digest is invalid"
            )
    if any(
        len(value) > MAX_SPEC_BYTES
        for value in (requirements_candidate, design_candidate)
    ):
        raise ProjectSpecError("UNSAFE_SPEC", "specification candidate is too large")
    _authority_check()
    try:
        inspected = inspect_pair_bytes(requirements_candidate, design_candidate)
    except ProjectSpecError:
        # Rejected structure is exempt only after current authority and all
        # predecessor identities have been verified, before publication effects.
        target.check()
        project, current_head = target.project, target.head
        if current_head != expected_git_head:
            raise ProjectSpecError("CONCURRENT_MODIFICATION", "Git HEAD changed before candidate admission")
        for kind, expected in (("requirements", expected_requirements_sha256),
                               ("design", expected_design_sha256)):
            path = project / "docs" / (kind + ".md")
            actual = digest(_read_file(path, kind)[0]) if path.exists() or path.is_symlink() else "absent"
            if actual != expected:
                raise ProjectSpecError("CONCURRENT_MODIFICATION", "spec predecessor changed before candidate admission")
        feedback = _workflow_candidate(project_root, requirements_candidate, design_candidate) if target.kind == "git" else None
        if feedback and feedback["status"] in {"correction_pending", "classification_required"}:
            return feedback
        raise
    if not all(
        bool(inspected[kind]["managed"]) for kind in ("requirements", "design")
    ):
        raise ProjectSpecError(
            "SPEC_TRANSACTION_INVALID", "both candidates must be canonically managed"
        )
    target.check()
    project, git_root, scope, head = target.project, target.storage_root, target.scope, target.head
    if head != expected_git_head:
        raise ProjectSpecError("CONCURRENT_MODIFICATION", "Git HEAD changed before publication")
    docs = project / "docs"
    if docs.exists() and (docs.is_symlink() or not docs.is_dir()):
        raise ProjectSpecError("UNSAFE_SPEC", "docs must be a real directory")
    root = _state_root(project, git_root)
    lock = _acquire_lock(_lock_root(project, git_root))
    project_descriptor: int | None = None
    docs_descriptor: int | None = None
    try:
        target.check()
        locked_head = target.head
        if locked_head != expected_git_head:
            raise ProjectSpecError(
                "CONCURRENT_MODIFICATION", "Git HEAD changed while awaiting publication"
            )
        project_descriptor = _open_directory(project, "project")
        try:
            os.mkdir("docs", 0o755, dir_fd=project_descriptor)
            os.fsync(project_descriptor)
        except FileExistsError:
            pass
        docs_descriptor = _open_child_directory(project_descriptor, "docs", "docs")
        _assert_directory_binding(project, project_descriptor, "project")
        _assert_child_binding(project_descriptor, "docs", docs_descriptor, "docs")
        originals = {
            kind: _read_optional_at(docs_descriptor, f"{kind}.md", kind)
            for kind in ("requirements", "design")
        }
        expected = {
            "requirements": expected_requirements_sha256,
            "design": expected_design_sha256,
        }
        actual = {kind: _cas_digest(value) for kind, value in originals.items()}
        candidates = {
            "requirements": requirements_candidate,
            "design": design_candidate,
        }
        after = {kind: digest(value) for kind, value in candidates.items()}
        receipt = {
            "schema": "maintain-project-specs.transaction.v1",
            "operation_id": operation_id,
            "project_scope": scope,
            "git_head": head,
            "before": expected,
            "after": after,
            "contract_status": inspected["status"],
        }
        if target.kind == "filesystem":
            receipt.pop("git_head")
            receipt.update(schema="maintain-project-specs.filesystem-transaction.v1",
                           filesystem_basis=target.basis)
        if _workflow_identity is not None:
            receipt["workflow_identity"] = _workflow_identity
        journal = root / f"{operation_id}.json"
        try:
            journal.lstat()
        except FileNotFoundError:
            existing = None
        else:
            existing, _text = _read_file(
                journal, "transaction journal", max_bytes=16 * 1024
            )
            if existing != stable_json(receipt):
                raise ProjectSpecError(
                    "SPEC_TRANSACTION_CONFLICT", "operation ID was already used"
                )
            if actual == after:
                _assert_publication_boundary(
                    project,
                    project_descriptor,
                    docs_descriptor,
                    expected_git_head,
                    originals,
                    _authority_check,
                    target.check,
                )
                return receipt
            if any(
                actual[kind] not in {expected[kind], after[kind]}
                for kind in actual
            ):
                raise ProjectSpecError(
                    "SPEC_TRANSACTION_RECOVERY_REQUIRED",
                    "interrupted publication contains unknown document bytes",
                )
        if existing is None and actual != expected:
            raise ProjectSpecError(
                "CONCURRENT_MODIFICATION", "specification bytes changed before publication"
            )
        feedback = _workflow_candidate(project_root, requirements_candidate, design_candidate) if target.kind == "git" else None
        if feedback and feedback["status"] in {"correction_pending", "classification_required"}:
            return feedback
        if existing is None:
            _write_file(journal, stable_json(receipt), 0o600)
        current_documents = dict(originals)
        written: list[str] = []
        try:
            _assert_publication_boundary(
                project,
                project_descriptor,
                docs_descriptor,
                expected_git_head,
                current_documents,
                _authority_check,
                target.check,
            )
            for kind in ("requirements", "design"):
                if current_documents[kind] == candidates[kind]:
                    continue
                _replace_at(
                    docs_descriptor,
                    f"{kind}.md",
                    candidates[kind],
                    current_documents[kind],
                )
                written.append(kind)
                current_documents[kind] = candidates[kind]
                _assert_publication_boundary(
                    project,
                    project_descriptor,
                    docs_descriptor,
                    expected_git_head,
                    current_documents,
                    _authority_check,
                    target.check,
                )
        except Exception:
            try:
                for kind in reversed(written):
                    _restore_at(
                        docs_descriptor,
                        f"{kind}.md",
                        originals[kind],
                        candidates[kind],
                    )
            except Exception as rollback_error:
                raise ProjectSpecError(
                    "SPEC_TRANSACTION_RECOVERY_REQUIRED",
                    "publication rollback failed; the private journal was retained",
                ) from rollback_error
            raise
        return receipt
    finally:
        if docs_descriptor is not None:
            os.close(docs_descriptor)
        if project_descriptor is not None:
            os.close(project_descriptor)
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


def _workflow_candidate(project: Path, requirements: bytes, design: bytes) -> dict | None:
    project = Path(os.path.abspath(project.expanduser()))
    from .ownership import snapshot
    if snapshot(project).kind != "active":
        return None
    import sys
    scripts = Path(__file__).resolve().parents[3] / "worktree/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    try:
        from workflow_corrections import spec_submission
        from workflow_state import WorkflowError
    except ImportError as error:
        raise ProjectSpecError("SPEC_CONFLICT", "active workflow candidate requires its original owner support") from error
    try:
        return spec_submission(project, requirements, design)
    except WorkflowError as error:
        raise ProjectSpecError(error.code, str(error)) from error


def publish_spec_pair(project_root: Path, *, expected_objective_sha256=None,
                      expected_basis_sha256=None, **arguments) -> dict[str, Any]:
    """Keep ordinary publication neutral; load adapters only for active leases."""
    import sys
    from .targets import resolve_target
    target = resolve_target(project_root)
    if target.kind == "filesystem":
        if expected_objective_sha256 is not None or expected_basis_sha256 is not None:
            raise ProjectSpecError("SPEC_CONFLICT", "filesystem publication cannot carry workflow authority")
        return _publish_spec_pair(project_root, **arguments)
    project = target.project
    from .ownership import snapshot, check
    ownership = snapshot(project)
    if ownership.kind != "active":
        if expected_objective_sha256 is not None or expected_basis_sha256 is not None:
            raise ProjectSpecError("SPEC_CONFLICT", "ordinary publication cannot carry workflow authority")
        return _publish_spec_pair(project_root, _authority_check=lambda: check(project, ownership), **arguments)
    scripts = Path(__file__).resolve().parents[3] / "worktree" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    try:
        from workflow_publication import publication_guard
        from workflow_state import WorkflowError
        from workflow_spec_checkout import SpecCheckoutError
    except ImportError as error:
        raise ProjectSpecError("SPEC_CONFLICT", "registered workflow publication requires current Worktree support") from error
    try:
        with publication_guard(project, objective_sha256=expected_objective_sha256,
                               basis_sha256=expected_basis_sha256) as check:
            # The original active adapter remains responsible for its authority;
            # the neutral lease CAS also detects retirement/rebinding mid-write.
            from .ownership import check as check_ownership
            def authority_check():
                check_ownership(project, ownership)
                check()
            identity = None
            if expected_objective_sha256 is not None or expected_basis_sha256 is not None:
                identity = {"objective_sha256": expected_objective_sha256,
                            "basis_sha256": expected_basis_sha256}
            return _publish_spec_pair(project_root, _authority_check=authority_check,
                                      _workflow_identity=identity,
                                      **arguments)
    except (WorkflowError, SpecCheckoutError) as error:
        raise ProjectSpecError(error.code, str(error)) from error
