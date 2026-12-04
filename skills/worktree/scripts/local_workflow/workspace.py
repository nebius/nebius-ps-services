"""Private working-copy snapshots, task histories and guarded local delivery.

Git success is not acceptance. The caller validates ``candidate_path`` and its
fingerprint, reconciles writer ownership, then applies that exact preparation.
No source hooks, filters, resets, stashes or remote operations are used.
"""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile
import time
import uuid

from workflow_security import contains_sensitive, python_reference_spans


class WorkspaceError(RuntimeError):
    """An unsafe or changed input; its diagnostic never includes file contents."""


class DestinationBusy(WorkspaceError):
    """Another local owner holds an overlapping destination delivery lane."""


_GENERATED = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".tox",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".cache",
        "dist",
        "build",
        "coverage",
        ".next",
        ".terraform",
        ".idea",
    }
)
_CREDENTIAL = re.compile(
    r"(?i)^(?:\.env(?:\..*)?|credentials(?:\..*)?|id_(?:rsa|ed25519|ecdsa)(?:\.pub)?|"
    r".*\.(?:pem|key|p12|pfx|jks|keystore))$"
)
_SAFE_EXAMPLES = {".env.example", ".env.sample", ".env.template"}


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".publish-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _read_json(path):
    return json.loads(Path(path).read_text())


def _git(path, *args, data=None, check=True, env=None, timeout=None):
    clean = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    clean.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Local workflow",
            "GIT_AUTHOR_EMAIL": "local@invalid",
            "GIT_COMMITTER_NAME": "Local workflow",
            "GIT_COMMITTER_EMAIL": "local@invalid",
        }
    )
    if env:
        clean.update(env)
    result = subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.autocrlf=false",
            "-c",
            "credential.helper=",
            "-c",
            "protocol.allow=never",
            "-c",
            "protocol.file.allow=always",
            "-c",
            "protocol.https.allow=always",
            "-c",
            "protocol.http.allow=always",
            "-c",
            "protocol.ssh.allow=always",
            "-c",
            "protocol.git.allow=always",
            "-C",
            str(path),
            *args,
        ],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=clean,
        check=False,
        timeout=timeout,
    )
    if check and result.returncode:
        raise WorkspaceError("Git operation failed: " + args[0])
    return result


def _text(path, *args):
    return _git(path, *args).stdout.decode().strip()


def _safe_relative(value):
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or any(p == ".." or p.casefold() == ".git" for p in path.parts)
    ):
        raise WorkspaceError("Unsafe relative path")
    if "\x00" in value or "\\" in value or path.as_posix() != value:
        raise WorkspaceError("Noncanonical relative path")
    return path


def _reason(name):
    parts = PurePosixPath(name).parts
    if any(p.casefold() in _GENERATED for p in parts):
        return "generated_or_environment"
    if any(_CREDENTIAL.fullmatch(p) and p not in _SAFE_EXAMPLES for p in parts):
        return "credential_path"
    return None


def _file(root, name):
    """Read a regular file with no symlink component and detect concurrent writes."""
    relative = _safe_relative(name)
    parent_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in relative.parts[:-1]:
            next_fd = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd
            )
            os.close(parent_fd)
            parent_fd = next_fd
        fd = os.open(
            relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd
        )
    except OSError as exc:
        os.close(parent_fd)
        raise WorkspaceError("Unsafe or changed source path: " + name) from exc
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise WorkspaceError("Special input: " + name)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read()
        after = os.fstat(fd)
        observed = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)

        def key(s):
            return (
                s.st_dev,
                s.st_ino,
                s.st_size,
                s.st_mtime_ns,
                s.st_ctime_ns,
                s.st_mode,
            )

        if key(before) != key(after) or key(after) != key(observed):
            raise WorkspaceError("Input changed while reading: " + name)
        return {
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "mode": stat.S_IMODE(after.st_mode),
        }, data
    finally:
        os.close(fd)
        os.close(parent_fd)


def _scan(root, *, git_ignore=False):
    """Return safe current files; excluded content is never copied or logged."""
    root = Path(root)
    manifest, content, excluded = {}, {}, []
    allowed, allowed_dirs = None, set()
    if (
        git_ignore
        and not _git(root, "rev-parse", "--show-toplevel", check=False).returncode
    ):
        allowed = {
            name.decode()
            for name in _git(
                root,
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                ".",
            ).stdout.split(b"\0")
            if name
        }
        allowed_dirs = {
            parent.as_posix()
            for name in allowed
            for parent in PurePosixPath(name).parents
        }
    for directory, dirs, files in os.walk(root, followlinks=False):
        for leaf in list(dirs):
            path = Path(directory) / leaf
            name = path.relative_to(root).as_posix()
            reason = _reason(name)
            if path.is_symlink():
                reason = "symlink"
            if reason is None and allowed is not None and name not in allowed_dirs:
                reason = "git_ignored"
            if reason:
                dirs.remove(leaf)
                if leaf.casefold() != ".git":
                    excluded.append({"path": name, "reason": reason})
        for leaf in sorted(files):
            path = Path(directory) / leaf
            name = path.relative_to(root).as_posix()
            if name.casefold() == ".git":
                continue
            reason = _reason(name)
            if reason is None and allowed is not None and name not in allowed:
                reason = "git_ignored"
            mode = path.lstat().st_mode
            if not stat.S_ISREG(mode):
                reason = "symlink" if stat.S_ISLNK(mode) else "special_file"
            if reason:
                excluded.append({"path": name, "reason": reason})
                continue
            entry, data = _file(root, name)
            text = data.decode("utf-8", errors="replace")
            spans = (
                python_reference_spans(text) if name.endswith(".py") else frozenset()
            )
            if contains_sensitive(text, reference_spans=spans):
                excluded.append({"path": name, "reason": "sensitive_content"})
                continue
            manifest[name], content[name] = entry, data
    return manifest, content, sorted(excluded, key=lambda item: item["path"])


def _source_scan(root):
    return _scan(root, git_ignore=True)


def fingerprint(path: Path) -> str:
    """Fingerprint safe current candidate/check inputs, including modes."""
    manifest, _, excluded = _scan(path)
    if any(
        item["reason"] not in ("git_ignored", "generated_or_environment")
        for item in excluded
    ):
        raise WorkspaceError("Candidate contains excluded sensitive or unsafe inputs")
    return _digest(manifest)


def _review_blocked(reason, changed, limit):
    result = {
        "status": "blocked",
        "reason": reason,
        "changed_paths": changed,
        "changed_path_count": len(changed),
    }
    if len(json.dumps(result, ensure_ascii=True).encode()) > limit:
        result.pop("changed_paths")
        result["changed_paths_sha256"] = _digest(changed)
        result["reason"] = "review_bound_exceeded"
    return result


def _review_git_preimages(capture, commit, manifest, changed):
    """Fetch changed baseline blobs only; never traverse the commit history."""
    if not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40,64}", commit):
        raise WorkspaceError("Review baseline commit is invalid")
    names = [name for name in changed if name in manifest]
    if not names:
        return {}
    entries = {}
    for row in _git(
        capture["repository"],
        "--literal-pathspecs",
        "ls-tree",
        "-r",
        "-z",
        commit,
        "--",
        *names,
    ).stdout.split(b"\0"):
        if row:
            metadata, name = row.split(b"\t", 1)
            mode, kind, oid = metadata.split()
            entries[name.decode()] = (mode, kind, oid)
    if set(entries) != set(names):
        raise WorkspaceError("Review baseline paths changed")
    content = {}
    for name in names:
        mode, kind, oid = entries[name]
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise WorkspaceError("Review baseline is not a regular file")
        data = _git(capture["repository"], "cat-file", "blob", oid.decode()).stdout
        expected = manifest[name]
        if (
            hashlib.sha256(data).hexdigest() != expected["sha256"]
            or len(data) != expected["size"]
            or bool(expected["mode"] & 0o111) != (mode == b"100755")
        ):
            raise WorkspaceError("Review baseline does not match its retained manifest")
        content[name] = data
    return content


def _review_text(name, data):
    try:
        value = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WorkspaceError("review_binary_content") from exc
    if any(ord(character) < 32 and character not in "\n\r\t" for character in value):
        raise WorkspaceError("review_binary_content")
    spans = python_reference_spans(value) if name.endswith(".py") else frozenset()
    if contains_sensitive(value, reference_spans=spans):
        raise WorkspaceError("review_sensitive_content")
    return value


def review_context(
    capture: dict,
    directory: Path,
    *,
    task_id=None,
    task_result=None,
    prepared=None,
    max_bytes=196608,
) -> dict:
    """Return complete bounded review text, or a content-free blocked result.

    A task uses its original recorded base, including on retry. Integration uses
    its retained pre-merge intent; delivery uses the exact current destination
    bound by its preparation. Hashes describe these sampled inputs, not ongoing
    writer exclusion or product acceptance. The caller still checks for changes
    after the read-only reviewer returns.
    """
    if type(max_bytes) is not int or not 256 <= max_bytes <= 2 * 1024 * 1024:
        raise WorkspaceError(
            "Review context bound must be between 256 and 2097152 bytes"
        )
    changed = []
    try:
        _validate_capture(capture)
        directory = _owned(capture, directory)
        root = Path(capture["workspace_root"])
        commit = None
        source = None
        claims = None
        retained = []
        if prepared is not None:
            if task_id is not None or task_result is not None:
                raise WorkspaceError("Review input kinds cannot be combined")
            if str(directory) != prepared["candidate_path"]:
                raise WorkspaceError("Review candidate differs from preparation")
            receipt_directory, after_content = _binding(capture, prepared)
            after = prepared["candidate_manifest"]
            excluded = []
            source = Path(capture["source_root"])
            before, before_content, _ = _source_scan(source)
            if (
                before != prepared["source_manifest"]
                or _git_state(source) != prepared["source_state"]
            ):
                raise WorkspaceError("Review destination changed after preparation")
            retained.append((receipt_directory / "preparation.json", prepared))
            kind, claims = "delivery", prepared["task_paths"]
        elif directory == Path(capture["integration_path"]):
            if task_result is None or task_id is not None:
                raise WorkspaceError("Integration review needs its exact task result")
            result_path = (
                root
                / "task-records"
                / f"{task_result['task_id']}-{task_result['attempt']}.json"
            )
            record = _read_json(result_path)
            intent_path = root / "integration-intent.json"
            intent = _read_json(intent_path)
            if (
                record.get("result") != task_result
                or intent["task_result"] != task_result
            ):
                raise WorkspaceError("Integration review authority changed")
            commit, before = intent["before"], intent["before_manifest"]
            head = _text(directory, "rev-parse", "HEAD")
            if head == commit:
                if _text(directory, "rev-parse", "MERGE_HEAD") != task_result["commit"]:
                    raise WorkspaceError("Integration review merge parent changed")
            else:
                receipt_path = (
                    root
                    / "integration-results"
                    / f"{task_result['task_id']}-{task_result['attempt']}.json"
                )
                receipt = _read_json(receipt_path)
                if receipt["commit"] != head or receipt["status"] != "integrated":
                    raise WorkspaceError("Integration review has later effects")
                retained.append((receipt_path, receipt))
            retained.extend([(result_path, record), (intent_path, intent)])
            kind, claims = "integration", task_result["claims"]
            after, after_content, excluded = _scan(directory, git_ignore=True)
        else:
            if task_id is None:
                raise WorkspaceError("Task review needs its task identity")
            record_path, record = _task_record(capture, directory, task_id)
            result = record.get("result")
            if (
                record["status"] != "finished"
                or result is None
                or (task_result is not None and result != task_result)
                or result["base_commit"] != record["base"]
                or result["task_id"] != record["task_id"]
                or result["attempt"] != record["attempt"]
            ):
                raise WorkspaceError("Task review has no matching finished candidate")
            before, commit = record["base_manifest"], record["base"]
            retained.append((record_path, record))
            kind, claims = "task", result["claims"]
            after, after_content, excluded = _scan(directory, git_ignore=True)
            if _digest(after) != result["candidate_fingerprint"]:
                raise WorkspaceError("Task review candidate changed after finishing")
        if any(
            item["reason"] not in ("git_ignored", "generated_or_environment")
            for item in excluded
        ):
            return _review_blocked("review_unsafe_inputs", changed, max_bytes)
        changed = _changes(before, after)
        if any(not _claimed(name, claims) for name in changed):
            return _review_blocked("review_unclaimed_changes", changed, max_bytes)
        if (
            len(json.dumps(changed).encode())
            + sum(
                manifest[name]["size"]
                for name in changed
                for manifest in (before, after)
                if name in manifest
            )
            > max_bytes
        ):
            return _review_blocked("review_bound_exceeded", changed, max_bytes)
        if commit is not None:
            before_content = _review_git_preimages(capture, commit, before, changed)
        # Refuse the entire packet before rendering any content if its raw text
        # cannot fit. The encoded result is also checked for metadata/JSON cost.
        if (
            sum(
                len(content.get(name, b""))
                for name in changed
                for content in (before_content, after_content)
            )
            > max_bytes
        ):
            return _review_blocked("review_bound_exceeded", changed, max_bytes)
        files = []
        for name in changed:
            item = {"path": name}
            for side, manifest, content in (
                ("before", before, before_content),
                ("after", after, after_content),
            ):
                item[side] = (
                    {**manifest[name], "text": _review_text(name, content[name])}
                    if name in manifest
                    else None
                )
            files.append(item)
        unchanged = {
            name: entry for name, entry in before.items() if name not in changed
        }
        result = {
            "status": "ready",
            "kind": kind,
            "changed_paths": changed,
            "files": files,
            "baseline_commit": commit,
            "baseline_fingerprint": _digest(before),
            "candidate_fingerprint": _digest(after),
            "unchanged_inputs": {
                "count": len(unchanged),
                "fingerprint": _digest(unchanged),
                "matches_baseline": True,
                "scope": "retained safe non-generated inputs",
            },
        }
        if len(json.dumps(result, ensure_ascii=True).encode()) > max_bytes:
            return _review_blocked("review_bound_exceeded", changed, max_bytes)
        _validate_capture(capture)
        if any(_read_json(path) != value for path, value in retained):
            raise WorkspaceError(
                "Review retained authority changed during construction"
            )
        observed, _, observed_excluded = _scan(directory, git_ignore=kind != "delivery")
        if observed != after or any(
            item["reason"] not in ("git_ignored", "generated_or_environment")
            for item in observed_excluded
        ):
            raise WorkspaceError("Review candidate changed during construction")
        if kind == "integration" and _text(directory, "rev-parse", "HEAD") != head:
            raise WorkspaceError("Review integration advanced during construction")
        if (
            kind == "integration"
            and head == commit
            and _text(directory, "rev-parse", "MERGE_HEAD") != task_result["commit"]
        ):
            raise WorkspaceError(
                "Review integration parent changed during construction"
            )
        if source is not None and (
            _source_scan(source)[0] != before
            or _git_state(source) != prepared["source_state"]
        ):
            raise WorkspaceError("Review destination changed during construction")
        return result
    except (WorkspaceError, OSError, ValueError, KeyError, TypeError) as exc:
        reason = (
            str(exc)
            if str(exc) in ("review_binary_content", "review_sensitive_content")
            else "review_inputs_changed_or_invalid"
        )
        return _review_blocked(reason, changed, max_bytes)


def _git_state(source):
    result = _git(source, "rev-parse", "--show-toplevel", check=False)
    if result.returncode:
        return {"present": False, "head": None, "branch": None, "index": None}
    root = Path(result.stdout.decode().strip()).resolve()
    head = _git(source, "rev-parse", "--verify", "HEAD", check=False)
    branch = _git(source, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    entries = _git(root, "ls-files", "--stage", "-z").stdout
    flags = _git(root, "ls-files", "-v", "-z").stdout
    pending = []
    if any(
        row.split(b"\t", 1)[0].rsplit(b" ", 1)[-1] != b"0"
        for row in entries.split(b"\0")
        if row
    ):
        pending.append("unmerged_index")
    for name in (
        "MERGE_HEAD",
        "CHERRY_PICK_HEAD",
        "REVERT_HEAD",
        "rebase-merge",
        "rebase-apply",
        "index.lock",
    ):
        location = Path(_text(root, "rev-parse", "--git-path", name))
        if not location.is_absolute():
            location = root / location
        if location.exists():
            pending.append(name)
    default = _git(
        root,
        "symbolic-ref",
        "--quiet",
        "--short",
        "refs/remotes/origin/HEAD",
        check=False,
    )
    default_name = default.stdout.decode().strip().removeprefix("origin/")
    config = _git(root, "config", "--local", "--null", "--list").stdout
    filters = _git(
        root,
        "config",
        "--local",
        "--name-only",
        "--get-regexp",
        r"^filter\.",
        check=False,
    ).stdout
    # Even status can execute a configured clean/process filter. Capture raw
    # working bytes without that observation; delivery fails explicitly below.
    status = (
        None
        if filters
        else _git(
            root, "status", "--porcelain=v1", "-z", "--untracked-files=all"
        ).stdout
    )
    remotes = _text(root, "remote").splitlines()
    return {
        "present": True,
        "root": str(root),
        "head": head.stdout.decode().strip() if not head.returncode else None,
        "branch": branch.stdout.decode().strip() if not branch.returncode else None,
        "index": hashlib.sha256(entries + b"\0" + flags).hexdigest(),
        "config": hashlib.sha256(config).hexdigest(),
        "checkout_filters": bool(filters),
        "remotes": remotes,
        "object_format": _text(root, "rev-parse", "--show-object-format"),
        "clean": status == b"" if status is not None else None,
        "pending": pending,
        "default_branch": default_name or "main",
        "scope": Path(source).resolve().relative_to(root).as_posix(),
    }


def _branch_policy(state):
    """Cached origin/HEAD is never authority to mutate a named source branch."""
    if not state["present"] or not state.get("branch"):
        return {"known": True, "defaults": []}
    remotes = state.get("remotes", [])
    if not remotes:
        return {"known": False, "defaults": []}
    defaults = []
    deadline = time.monotonic() + 8
    for remote in remotes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"known": False, "defaults": sorted(set(defaults))}
        try:
            result = _git(
                state["root"],
                "ls-remote",
                "--symref",
                "--exit-code",
                "--upload-pack=git-upload-pack",
                "--",
                remote,
                "HEAD",
                check=False,
                timeout=remaining,
                env={
                    "GIT_SSH_COMMAND": "ssh -oBatchMode=yes -oConnectTimeout=3",
                    "GIT_ASKPASS": "/usr/bin/false",
                    "SSH_ASKPASS": "/usr/bin/false",
                },
            )
        except subprocess.TimeoutExpired:
            return {"known": False, "defaults": sorted(set(defaults))}
        if result.returncode:
            return {"known": False, "defaults": sorted(set(defaults))}
        names = [
            line.split(b"\t", 1)[0].removeprefix(b"ref: refs/heads/").decode()
            for line in result.stdout.splitlines()
            if line.startswith(b"ref: refs/heads/") and line.endswith(b"\tHEAD")
        ]
        if len(names) != 1:
            return {"known": False, "defaults": sorted(set(defaults))}
        defaults.extend(names)
    return {"known": True, "defaults": sorted(set(defaults))}


def _commit(
    repo,
    manifest,
    content,
    parents=(),
    message="Working inputs",
    *,
    base_tree=None,
    scope=".",
    changed=None,
):
    index = Path(repo) / (".snapshot-index-" + uuid.uuid4().hex)
    env = {"GIT_INDEX_FILE": str(index)}
    try:
        _git(repo, "read-tree", base_tree or "--empty", env=env)
        entries = bytearray()
        oid_length = (
            64 if _text(repo, "rev-parse", "--show-object-format") == "sha256" else 40
        )
        for name in sorted(manifest if changed is None else changed):
            _safe_relative(name)
            destination = name if scope == "." else scope + "/" + name
            if name not in manifest:
                entries.extend(
                    b"0 " + b"0" * oid_length + b"\t" + destination.encode() + b"\0"
                )
                continue
            oid = _git(
                repo, "hash-object", "-w", "--stdin", data=content[name]
            ).stdout.strip()
            mode = b"100755" if manifest[name]["mode"] & 0o111 else b"100644"
            entries.extend(mode + b" " + oid + b"\t" + destination.encode() + b"\0")
        if entries:
            _git(
                repo, "update-index", "-z", "--index-info", data=bytes(entries), env=env
            )
        tree = _text_env(repo, env, "write-tree")
        parent_args = [part for parent in parents for part in ("-p", parent)]
        return _text(repo, "commit-tree", tree, *parent_args, "-m", message)
    finally:
        index.unlink(missing_ok=True)


def _text_env(repo, env, *args):
    return _git(repo, *args, env=env).stdout.decode().strip()


def _tree(repo, commit):
    entries, content = {}, {}
    for row in _git(repo, "ls-tree", "-r", "-z", commit).stdout.split(b"\0"):
        if not row:
            continue
        info, name_bytes = row.split(b"\t", 1)
        mode, kind, oid = info.split()
        name = name_bytes.decode()
        _safe_relative(name)
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise WorkspaceError("Unsafe Git tree entry: " + name)
        data = _git(repo, "cat-file", "blob", oid.decode()).stdout
        content[name] = data
        entries[name] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "mode": 0o755 if mode == b"100755" else 0o644,
        }
    return entries, content


def _same_git(a, b):
    """Git represents the executable bit, not arbitrary source permission bits."""
    if a is None or b is None:
        return a is b
    return a["sha256"] == b["sha256"] and bool(a["mode"] & 0o111) == bool(
        b["mode"] & 0o111
    )


def _same(a, b):
    return a == b


def _apply_owned_modes(root, modes):
    for name, mode in modes.items():
        _safe_relative(name)
        if mode is None:
            continue
        _file(root, name)
        os.chmod(Path(root) / name, mode, follow_symlinks=False)


def _changes(before, after):
    return sorted(
        name
        for name in before.keys() | after.keys()
        if not _same(before.get(name), after.get(name))
    )


def _owned(capture, path):
    path = Path(path).resolve()
    root = Path(capture["workspace_root"]).resolve()
    if not path.is_relative_to(root) or path == root:
        raise WorkspaceError("Path is outside this workspace")
    return path


def _validate_capture(capture):
    path = Path(capture["workspace_root"]) / "capture.json"
    if _read_json(path) != capture:
        raise WorkspaceError("Capture metadata changed")


def destination_scope(capture):
    """Identify the real Git worktree, or the canonical non-Git project root."""
    _validate_capture(capture)
    source = Path(capture["source_root"])
    if not source.is_absolute() or source.resolve() != source or not source.is_dir():
        raise WorkspaceError("Destination root is not a canonical directory")
    result = _git(source, "rev-parse", "--show-toplevel", check=False)
    if result.returncode:
        kind, root = "directory", source
    else:
        kind, root = "git-worktree", Path(result.stdout.decode().strip())
        if (
            not root.is_absolute()
            or root.resolve() != root
            or not source.is_relative_to(root)
        ):
            raise WorkspaceError("Git destination root is not canonical")
    original = capture["git"]
    if bool(original["present"]) != (kind == "git-worktree") or (
        original["present"] and str(root) != original["root"]
    ):
        raise WorkspaceError("Destination ownership changed since capture")
    info = root.stat()
    return {
        "kind": kind,
        "root": str(root),
        "device": info.st_dev,
        "inode": info.st_ino,
        "key": _digest({"root": str(root)}),
    }


def _destination_lock_root(lock_root):
    if lock_root is None:
        state = Path(
            os.environ.get(
                "LOCAL_WORKFLOW_STATE_HOME",
                str(Path.home() / ".local/state/agent-workflows"),
            )
        ).expanduser()
        lock_root = state / "destination-locks"
    location = Path(lock_root)
    if not location.is_absolute() or ".." in location.parts:
        raise WorkspaceError(
            "Destination lock directory must be canonical and absolute"
        )
    for directory in (*reversed(location.parents), location):
        try:
            info = directory.lstat()
        except FileNotFoundError:
            try:
                directory.mkdir(mode=0o700)
            except FileExistsError:
                pass
            info = directory.lstat()
        sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in {0, os.getuid()}
            or info.st_mode & 0o022
            and not sticky
            or directory == location
            and (info.st_uid != os.getuid() or info.st_mode & 0o077)
        ):
            raise WorkspaceError("Unsafe destination lock directory")
    return location


@contextmanager
def destination_lock(capture, *, lock_root=None, blocking=False):
    """Hold prepare/check/review/apply as one lane, without locking user Git files.

    Private shared ancestor locks and an exclusive scope lock exclude overlapping
    roots. Unrelated non-Git siblings share ancestors and can proceed together.
    Every project within a Git worktree uses that worktree's same exclusive root.
    """
    if type(blocking) is not bool:
        raise WorkspaceError("Invalid destination lock mode")
    scope = destination_scope(capture)
    root = Path(scope["root"])
    directory = _destination_lock_root(lock_root)
    held = []
    try:
        for node in (*reversed(root.parents), root):
            path = directory / (_digest({"root": str(node)}) + ".lock")
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            held.append(fd)
            info = os.fstat(fd)
            observed = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
                or info.st_mode & 0o077
                or (info.st_dev, info.st_ino) != (observed.st_dev, observed.st_ino)
            ):
                raise WorkspaceError("Unsafe destination lock file")
            mode = fcntl.LOCK_EX if node == root else fcntl.LOCK_SH
            try:
                fcntl.flock(fd, mode | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError as error:
                raise DestinationBusy(
                    "An overlapping destination delivery is active"
                ) from error
        if destination_scope(capture) != scope:
            raise WorkspaceError("Destination identity changed during lock admission")
        yield scope
    finally:
        for fd in reversed(held):
            os.close(fd)


def capture(source: Path, run_dir: Path) -> dict:
    """Capture current working files, never stage or modify the original checkout."""
    source, run_dir = Path(source).resolve(), Path(run_dir).resolve()
    if run_dir.is_relative_to(source) or source.is_relative_to(run_dir):
        raise WorkspaceError("Workspace and source must be separate trees")
    if not source.is_dir():
        raise WorkspaceError("Source is not a directory")
    workspace = run_dir / "workspace"
    workspace.mkdir(parents=True, mode=0o700)
    os.chmod(workspace, 0o700)
    state = _git_state(source)
    if state.get("pending"):
        raise WorkspaceError("Source has an unfinished Git writer")
    manifest, content, excluded = _source_scan(source)
    repo = workspace / "repository"
    repo.mkdir(mode=0o700)
    _git(
        repo,
        "init",
        "--quiet",
        "--initial-branch=integration",
        "--object-format=" + state.get("object_format", "sha1"),
    )
    commit = _commit(repo, manifest, content)
    _git(repo, "update-ref", "refs/heads/integration", commit)
    integration = workspace / "integration"
    _git(repo, "worktree", "add", "--quiet", "--detach", str(integration), commit)
    _apply_owned_modes(
        integration, {name: row["mode"] for name, row in manifest.items()}
    )
    if _git_state(source) != state or _source_scan(source)[0] != manifest:
        raise WorkspaceError("Source changed during capture")
    if state["present"]:
        index_path = Path(_text(source, "rev-parse", "--git-path", "index"))
        if not index_path.is_absolute():
            index_path = source / index_path
        if index_path.exists():
            target = workspace / "original-index"
            target.write_bytes(index_path.read_bytes())
            target.chmod(0o600)
    result = {
        "version": 1,
        "source_root": str(source),
        "workspace_root": str(workspace),
        "repository": str(repo),
        "integration_path": str(integration),
        "input_commit": commit,
        "git": state,
        "manifest": manifest,
        "excluded": excluded,
        "required_inputs_missing": [item["path"] for item in excluded],
    }
    _write_json(workspace / "capture.json", result)
    return result


def create_task(
    capture: dict, task_id: str, attempt: int, *, prior_result=None
) -> Path:
    _validate_capture(capture)
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", task_id)
        or type(attempt) is not int
        or attempt < 1
    ):
        raise WorkspaceError("Invalid task identity")
    root = Path(capture["workspace_root"])
    record = root / "task-records" / f"{task_id}-{attempt}.json"
    if record.exists():
        raise WorkspaceError("Task attempt already exists")
    if prior_result is not None:
        prior_path = (
            root / "task-records" / f"{task_id}-{prior_result.get('attempt')}.json"
        )
        if (
            prior_result.get("task_id") != task_id
            or prior_result.get("attempt", attempt) >= attempt
            or not prior_path.is_file()
            or _read_json(prior_path).get("result") != prior_result
        ):
            raise WorkspaceError("Retry does not identify a retained task candidate")
    base = _text(capture["integration_path"], "rev-parse", "HEAD")
    path = root / "tasks" / f"{task_id}-{attempt}"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    _write_json(
        record,
        {
            "task_id": task_id,
            "attempt": attempt,
            "path": str(path),
            "base": base,
            "status": "creating",
        },
    )
    _git(
        capture["repository"], "worktree", "add", "--quiet", "--detach", str(path), base
    )
    integration_manifest = _scan(capture["integration_path"], git_ignore=True)[0]
    task_manifest = _scan(path, git_ignore=True)[0]
    _apply_owned_modes(
        path,
        {
            name: row["mode"]
            for name, row in integration_manifest.items()
            if _same_git(row, task_manifest.get(name))
        },
    )
    base_manifest = _scan(path, git_ignore=True)[0]
    conflicts = []
    if prior_result is not None:
        merged = _git(
            path, "merge", "--no-commit", "--no-ff", prior_result["commit"], check=False
        )
        conflicts = [
            name.decode()
            for name in _git(
                path, "diff", "--name-only", "--diff-filter=U", "-z"
            ).stdout.split(b"\0")
            if name
        ]
        if merged.returncode and not conflicts:
            raise WorkspaceError("Retry merge failed; creating intent retained")
        _apply_owned_modes(
            path,
            {
                name: mode
                for name, mode in prior_result["modes"].items()
                if name not in conflicts
            },
        )
    _write_json(
        record,
        {
            "task_id": task_id,
            "attempt": attempt,
            "path": str(path),
            "base": base,
            "base_manifest": base_manifest,
            "status": "active",
            "prior_result": prior_result,
            "conflict_paths": conflicts,
        },
    )
    return path


def _task_record(capture, task_dir, task_id):
    _validate_capture(capture)
    task_dir = _owned(capture, task_dir)
    for path in (Path(capture["workspace_root"]) / "task-records").glob("*.json"):
        record = _read_json(path)
        if record["path"] == str(task_dir) and record["task_id"] == task_id:
            return path, record
    raise WorkspaceError("Unknown task checkout")


def _claimed(name, claims):
    for claim in claims:
        if not isinstance(claim, str):
            raise WorkspaceError("Claims must be relative path strings")
        base = claim[:-3] if claim.endswith("/**") else claim
        _safe_relative(base)
        if any(character in base for character in ("*", "?", "[", "]", ":")) or any(
            ord(c) < 32 for c in base
        ):
            raise WorkspaceError("Claims must be exact paths or trailing /** subtrees")
        if name == base or (claim.endswith("/**") and name.startswith(base + "/")):
            return True
    return False


def finish_task(capture: dict, task_dir: Path, task_id: str, claims) -> dict:
    record_path, record = _task_record(capture, task_dir, task_id)
    if record["status"] == "finished":
        if (
            _digest(_scan(task_dir, git_ignore=True)[0])
            != record["result"]["candidate_fingerprint"]
        ):
            raise WorkspaceError("Finished task candidate changed")
        return record["result"]
    if record["status"] != "active":
        raise WorkspaceError("Task ownership is uncertain")
    manifest, content, excluded = _scan(task_dir, git_ignore=True)
    unsafe = [
        item["path"]
        for item in excluded
        if item["reason"] not in ("generated_or_environment", "git_ignored")
    ]
    if unsafe:
        raise WorkspaceError(
            "Task contains excluded required inputs: " + ", ".join(unsafe)
        )
    before = record["base_manifest"]
    changed = _changes(before, manifest)
    outside = [name for name in changed if not _claimed(name, claims)]
    if outside:
        raise WorkspaceError("Task changed unclaimed paths: " + ", ".join(outside))
    commit = (
        _commit(
            capture["repository"],
            manifest,
            content,
            [record["base"]],
            "Task " + task_id,
        )
        if changed
        else record["base"]
    )
    if _scan(task_dir, git_ignore=True)[0] != manifest:
        raise WorkspaceError("Task changed while finishing")
    result = {
        "status": "committed" if changed else "nochange",
        "task_id": task_id,
        "attempt": record["attempt"],
        "commit": commit,
        "base_commit": record["base"],
        "changed_paths": changed,
        "modes": {
            name: manifest[name]["mode"] if name in manifest else None
            for name in changed
        },
        "claims": list(claims),
        "candidate_fingerprint": _digest(manifest),
    }
    _write_json(record_path, {**record, "status": "finished", "result": result})
    return result


def close_task(
    capture: dict, task_dir: Path, task_id: str, *, observed_quiescent=False
) -> dict:
    """Retain a stopped rejected candidate without any acceptance or integration."""
    if observed_quiescent is not True:
        raise WorkspaceError("Task writer quiescence must be observed")
    path, record = _task_record(capture, task_dir, task_id)
    if record["status"] == "creating":
        raise WorkspaceError("Task creation effects must first be reconciled")
    if record["status"] in ("finished", "closed"):
        return record
    manifest, _, excluded = _scan(task_dir, git_ignore=True)
    closed = {
        **record,
        "status": "closed",
        "candidate_fingerprint": _digest(manifest),
        "excluded": excluded,
    }
    _write_json(path, closed)
    return closed


def _recovery_scan(path):
    """Capture all ordinary inputs, including ignored but nongenerated edits."""
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise WorkspaceError("Recovery candidate must have a canonical path")
    manifest, content, excluded = _scan(path)
    if any(row["reason"] != "generated_or_environment" for row in excluded):
        raise WorkspaceError("Recovery candidate contains unsafe excluded inputs")
    for name, fact in manifest.items():
        info = (path / name).lstat()
        if info.st_nlink != 1 or fact["mode"] & 0o7000:
            raise WorkspaceError("Recovery candidate has unsafe file ownership")
    return manifest, content


def _recovery_basis(capture, record):
    before = record.get("base_manifest")
    if not isinstance(before, dict):
        raise WorkspaceError("Recovery requires the original task base")
    git_manifest, _ = _tree(capture["repository"], record["base"])
    if set(before) != set(git_manifest) or any(
        not _same_git(fact, git_manifest[name]) for name, fact in before.items()
    ):
        raise WorkspaceError("Recovery task base differs from its original Git tree")
    if record["base"] == capture["input_commit"] and before != capture["manifest"]:
        raise WorkspaceError("Recovery original capture modes or bytes changed")
    return before


def _recovery_claims(before, after, claims):
    if not isinstance(claims, (list, tuple)) or not claims:
        raise WorkspaceError("Recovery requires explicit current task claims")
    # Validate every claim even if there are no changed files.
    for claim in claims:
        _claimed("__validate_claim__", [claim])
    changed = _changes(before, after)
    if any(not _claimed(name, claims) for name in changed):
        raise WorkspaceError("Recovery candidate changed an unclaimed path")
    return changed


def _immutable_json(path, value):
    """Publish once; interrupted artifacts never replace an existing proof."""
    raw = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(Path(path).parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _private_recovery_directory(path):
    info = path.lstat()
    if (
        path.resolve() != path
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise WorkspaceError("Unsafe recovery artifact directory")


def salvage_candidate(
    capture,
    task_dir,
    task_id,
    claims,
    *,
    observed_quiescent=False,
    expected_fingerprint=None,
):
    """Retain a stopped candidate without rewriting its original failed result.

    The recovery owner authenticates process quiescence and its task ledger.
    This owner binds the original capture/base, complete bytes and modes, and
    newly authorized claims. The artifact conveys no validation credit.
    """
    if observed_quiescent is not True:
        raise WorkspaceError("Recovery requires observed writer quiescence")
    if not isinstance(task_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", task_id
    ):
        raise WorkspaceError("Invalid recovery task identity")
    task_dir = Path(task_dir)
    record_path, record = _task_record(capture, task_dir, task_id)
    if record.get("status") not in {"finished", "closed"}:
        raise WorkspaceError("Recovery requires a stopped task record")
    before = _recovery_basis(capture, record)
    manifest, content = _recovery_scan(task_dir)
    fingerprint = _digest(manifest)
    retained = record.get("result", {}).get("candidate_fingerprint") or record.get(
        "candidate_fingerprint"
    )
    if retained != fingerprint or (
        expected_fingerprint is not None and expected_fingerprint != fingerprint
    ):
        raise WorkspaceError("Stopped recovery candidate changed")
    changed = _recovery_claims(before, manifest, claims)
    parent = Path(capture["workspace_root"]) / "salvage"
    parent.mkdir(mode=0o700, exist_ok=True)
    _private_recovery_directory(parent)
    directory = parent / uuid.uuid4().hex
    directory.mkdir(mode=0o700)
    snapshot = directory / "candidate"
    _write_tree(snapshot, manifest, content)
    if _recovery_scan(snapshot)[0] != manifest:
        raise WorkspaceError("Recovery artifact differs from retained candidate")
    if _read_json(record_path) != record or _recovery_scan(task_dir)[0] != manifest:
        raise WorkspaceError("Recovery source changed during preservation")
    seed = {
        "schema": "local-workflow/candidate-salvage-v1",
        "artifact_path": str(directory / "salvage.json"),
        "candidate_path": str(snapshot),
        "capture_digest": _digest(capture),
        "task_id": task_id,
        "source_attempt": record["attempt"],
        "source_path": str(task_dir),
        "source_record": str(record_path),
        "source_record_digest": _digest(record),
        "base_commit": record["base"],
        "base_manifest": before,
        "candidate_manifest": manifest,
        "candidate_fingerprint": fingerprint,
        "changed_paths": changed,
        "capture_delta": _changes(capture["manifest"], manifest),
        "inherited_base_delta": _changes(capture["manifest"], before),
        "authorized_claims": list(claims),
        "observed_quiescent": True,
        "validation_credit": False,
    }
    _immutable_json(directory / "salvage.json", seed)
    return seed


def validate_salvage(capture, seed, claims):
    """Authenticate an immutable seed; never infer acceptance or writer liveness."""
    _validate_capture(capture)
    if (
        not isinstance(seed, dict)
        or seed.get("schema") != "local-workflow/candidate-salvage-v1"
    ):
        raise WorkspaceError("Invalid recovery seed")
    artifact = Path(seed.get("artifact_path", ""))
    parent = Path(capture["workspace_root"]) / "salvage"
    if (
        artifact.parent.parent != parent
        or artifact.name != "salvage.json"
        or not re.fullmatch(r"[0-9a-f]{32}", artifact.parent.name)
        or artifact.resolve() != artifact
        or seed.get("candidate_path") != str(artifact.parent / "candidate")
    ):
        raise WorkspaceError("Recovery artifact is outside its original workspace")
    _private_recovery_directory(parent)
    _private_recovery_directory(artifact.parent)
    _private_recovery_directory(artifact.parent / "candidate")
    info = artifact.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
        or info.st_size > 16 * 1024 * 1024
    ):
        raise WorkspaceError("Unsafe recovery artifact")
    if _read_json(artifact) != seed or seed.get("capture_digest") != _digest(capture):
        raise WorkspaceError("Recovery artifact or original capture changed")
    record_path, record = _task_record(capture, seed["source_path"], seed["task_id"])
    if (
        str(record_path) != seed.get("source_record")
        or _digest(record) != seed.get("source_record_digest")
        or record.get("status") not in {"finished", "closed"}
        or record.get("attempt") != seed.get("source_attempt")
        or record.get("base") != seed.get("base_commit")
        or seed.get("observed_quiescent") is not True
        or seed.get("validation_credit") is not False
    ):
        raise WorkspaceError("Recovery original stopped record changed")
    before = _recovery_basis(capture, record)
    manifest, _ = _recovery_scan(Path(seed["candidate_path"]))
    if (
        before != seed.get("base_manifest")
        or manifest != seed.get("candidate_manifest")
        or _digest(manifest) != seed.get("candidate_fingerprint")
        or _recovery_scan(Path(seed["source_path"]))[0] != manifest
        or _changes(capture["manifest"], manifest) != seed.get("capture_delta")
        or _changes(capture["manifest"], before) != seed.get("inherited_base_delta")
        or _recovery_claims(before, manifest, claims) != seed.get("changed_paths")
    ):
        raise WorkspaceError("Recovery candidate binding changed")
    return seed


def seed_candidate(capture, task_id, attempt, seed, claims):
    """Create an exact new coding/validation attempt from an authenticated seed."""
    validate_salvage(capture, seed, claims)
    if (
        task_id != seed["task_id"]
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", task_id)
        or type(attempt) is not int
        or attempt <= seed["source_attempt"]
    ):
        raise WorkspaceError("Recovery attempt must advance the original task")
    root = Path(capture["workspace_root"])
    record_path = root / "task-records" / f"{task_id}-{attempt}.json"
    if record_path.exists():
        raise WorkspaceError("Recovery attempt already exists; reconcile its effects")
    path = root / "tasks" / f"{task_id}-{attempt}"
    if path.exists() or path.is_symlink():
        raise WorkspaceError("Recovery checkout already exists")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    provenance = {"artifact_path": seed["artifact_path"], "digest": _digest(seed)}
    intent = {
        "task_id": task_id,
        "attempt": attempt,
        "path": str(path),
        "base": seed["base_commit"],
        "base_manifest": seed["base_manifest"],
        "status": "creating",
        "recovery_seed": provenance,
    }
    _write_json(record_path, intent)
    _git(
        capture["repository"],
        "worktree",
        "add",
        "--quiet",
        "--detach",
        str(path),
        seed["base_commit"],
    )
    manifest, content = _recovery_scan(Path(seed["candidate_path"]))
    for name in set(seed["base_manifest"]) - set(manifest):
        _file(path, name)
        (path / name).unlink()
    for name, fact in manifest.items():
        destination = path / name
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if destination.is_dir() and not destination.is_symlink():
            # A complete directory-to-file delta removed every contained input
            # above. Never recursively erase an unexpected surviving entry.
            for directory, _, _ in os.walk(destination, topdown=False):
                Path(directory).rmdir()
        fd = os.open(
            destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "wb") as stream:
            stream.write(content[name])
            os.fchmod(stream.fileno(), fact["mode"])
    validate_salvage(capture, seed, claims)
    if _recovery_scan(path)[0] != manifest:
        raise WorkspaceError("Seeded recovery checkout changed")
    _write_json(
        record_path,
        {**intent, "status": "active", "prior_result": None, "conflict_paths": []},
    )
    return path


def integrate_task(capture: dict, task_result: dict) -> dict:
    _validate_capture(capture)
    if task_result.get("status") not in ("committed", "nochange"):
        raise WorkspaceError("Task has no finished result")
    root = Path(capture["workspace_root"])
    record = _read_json(
        root
        / "task-records"
        / f"{task_result['task_id']}-{task_result['attempt']}.json"
    )
    if record.get("result") != task_result:
        raise WorkspaceError("Task result does not match its retained receipt")
    integration = Path(capture["integration_path"])
    receipt = (
        root
        / "integration-results"
        / f"{task_result['task_id']}-{task_result['attempt']}.json"
    )
    if _git_state(integration).get("pending") or not _git_state(integration)["clean"]:
        raise WorkspaceError("Integration has unresolved changes")
    if not _git(
        integration,
        "merge-base",
        "--is-ancestor",
        task_result["commit"],
        "HEAD",
        check=False,
    ).returncode:
        if not receipt.exists() and task_result["modes"]:
            parents = _text(
                integration, "rev-list", "--parents", "-n", "1", "HEAD"
            ).split()
            if task_result["commit"] not in parents:
                raise WorkspaceError(
                    "Interrupted integration has later history; reconcile before replay"
                )
            _apply_owned_modes(integration, task_result["modes"])
        result = {
            "status": "integrated",
            "candidate_path": str(integration),
            "commit": _text(integration, "rev-parse", "HEAD"),
        }
        _write_json(receipt, result)
        return result
    _write_json(
        root / "integration-intent.json",
        {
            "before": _text(integration, "rev-parse", "HEAD"),
            "task_result": task_result,
            "before_manifest": _scan(integration, git_ignore=True)[0],
        },
    )
    command = _git(
        integration, "merge", "--no-edit", "--no-ff", task_result["commit"], check=False
    )
    conflicts = _git(integration, "diff", "--name-only", "--diff-filter=U", "-z").stdout
    if command.returncode:
        return {
            "status": "conflict",
            "candidate_path": str(integration),
            "conflict_paths": [
                name.decode() for name in conflicts.split(b"\0") if name
            ],
            "task_result": task_result,
        }
    _apply_owned_modes(integration, task_result["modes"])
    result = {
        "status": "integrated",
        "candidate_path": str(integration),
        "commit": _text(integration, "rev-parse", "HEAD"),
    }
    _write_json(receipt, result)
    return result


def complete_integration(capture: dict, task_result: dict) -> dict:
    """Commit an explicitly resolved owned merge; the caller still runs checks."""
    _validate_capture(capture)
    root = Path(capture["workspace_root"])
    intent = _read_json(root / "integration-intent.json")
    if intent["task_result"] != task_result:
        raise WorkspaceError("Resolution does not match integration intent")
    integration = Path(capture["integration_path"])
    if _text(integration, "rev-parse", "HEAD") != intent["before"]:
        return integrate_task(capture, task_result)
    if _text(integration, "rev-parse", "MERGE_HEAD") != task_result["commit"]:
        raise WorkspaceError("Resolution merge parent changed")
    manifest, content, excluded = _scan(integration, git_ignore=True)
    if any(
        item["reason"] not in ("git_ignored", "generated_or_environment")
        for item in excluded
    ):
        raise WorkspaceError("Resolution contains unsafe inputs")
    before = intent["before_manifest"]
    if any(
        not _claimed(name, task_result["claims"]) for name in _changes(before, manifest)
    ):
        raise WorkspaceError("Resolution changed unclaimed paths")
    # Use plumbing for the exact screened tree, then only refresh this owned index.
    commit = _commit(
        capture["repository"],
        manifest,
        content,
        [intent["before"], task_result["commit"]],
        "Resolve task integration",
    )
    if _scan(integration, git_ignore=True)[0] != manifest:
        raise WorkspaceError("Resolution changed before commit")
    _git(integration, "read-tree", "--reset", commit)
    _git(integration, "update-ref", "HEAD", commit, intent["before"])
    for name in ("MERGE_HEAD", "MERGE_MSG", "MERGE_MODE", "AUTO_MERGE"):
        location = Path(_text(integration, "rev-parse", "--git-path", name))
        if not location.is_absolute():
            location = integration / location
        location.unlink(missing_ok=True)
    result = {
        "status": "integrated",
        "candidate_path": str(integration),
        "commit": commit,
    }
    _write_json(
        root
        / "integration-results"
        / f"{task_result['task_id']}-{task_result['attempt']}.json",
        result,
    )
    return result


def _assert_quiescent(capture, writer_state):
    _validate_capture(capture)
    if not isinstance(writer_state, dict):
        raise WorkspaceError("A fresh caller-owned writer observation is required")
    observed = writer_state.get("observed_at")
    if (
        writer_state.get("quiescent") is not True
        or writer_state.get("source_root") != capture["source_root"]
        or writer_state.get("active_attempts") != []
        or writer_state.get("unresolved_attempts") != []
        or type(observed) not in (int, float)
        or not 0 <= time.time() - observed <= 60
    ):
        raise WorkspaceError("Writer ownership is unknown, active or stale")
    records = Path(capture["workspace_root"]) / "task-records"
    for path in records.glob("*.json"):
        if _read_json(path)["status"] not in ("finished", "closed"):
            raise WorkspaceError("Task writers remain active or uncertain")


def _write_tree(path, manifest, content):
    path.mkdir(parents=True, mode=0o700)
    for name, entry in manifest.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        target.write_bytes(content[name])
        target.chmod(entry["mode"])


def _delivery_history(capture, state, manifest, content, changed, integration_commit):
    """Reference existing local ancestry without copying excluded source files."""
    repo = Path(capture["repository"])
    objects = Path(
        _text(
            state["root"],
            "rev-parse",
            "--path-format=absolute",
            "--git-path",
            "objects",
        )
    )
    if "\n" in str(objects):
        raise WorkspaceError("Unsupported object directory")
    alternate = repo / ".git" / "objects" / "info" / "alternates"
    alternate.write_text(str(objects) + "\n")
    alternate.chmod(0o600)
    return _commit(
        repo,
        manifest,
        content,
        [state["head"], integration_commit],
        "Merge local workflow delivery",
        base_tree=state["head"],
        scope=state["scope"],
        changed=changed,
    )


def _resolved_preparation(capture, run_dir, resolution, writer_state):
    directory = _owned(capture, resolution["directory"])
    if (
        _read_json(directory / "preparation.json") != resolution
        or resolution["status"] != "conflict"
    ):
        raise WorkspaceError("Resolution does not identify an original conflict")
    source = Path(capture["source_root"])
    current, _, _ = _source_scan(source)
    if (
        current != resolution["source_manifest"]
        or _git_state(source) != resolution["source_state"]
    ):
        raise WorkspaceError("Conflict source changed; prepare again before resolving")
    manifest, content, excluded = _scan(resolution["candidate_path"])
    if any(
        item["reason"] not in ("git_ignored", "generated_or_environment")
        for item in excluded
    ):
        raise WorkspaceError("Resolution contains excluded inputs")
    if any(
        name not in resolution["task_paths"] for name in _changes(current, manifest)
    ):
        raise WorkspaceError("Resolution changed an unrelated path")
    if (
        _text(capture["integration_path"], "rev-parse", "HEAD")
        != resolution["integration_commit"]
    ):
        raise WorkspaceError("Integration changed after conflict")
    identifier = uuid.uuid4().hex
    directory = Path(capture["workspace_root"]) / "deliveries" / identifier
    candidate = directory / "candidate"
    _write_tree(candidate, manifest, content)
    result = {
        **resolution,
        "id": identifier,
        "directory": str(directory),
        "candidate_path": str(candidate),
        "status": "prepared",
        "conflict_paths": [],
        "candidate_manifest": manifest,
        "candidate_fingerprint": _digest(manifest),
        "changed_paths": _changes(current, manifest),
        "resolves": resolution["id"],
        "result_branch": "local-workflow/" + identifier,
    }
    if not result["changed_paths"]:
        result["mode"] = "nochange"
    if result["mode"] in ("merge", "feature") and result["source_state"].get("head"):
        result["delivery_commit"] = _delivery_history(
            capture,
            result["source_state"],
            manifest,
            content,
            result["changed_paths"],
            result["integration_commit"],
        )
    _write_json(directory / "preparation.json", result)
    return result


def prepare_delivery(
    capture: dict, run_dir: Path, *, writer_state=None, resolution=None
) -> dict:
    """Reconcile task-only changes against *current* source inputs and branch."""
    _assert_quiescent(capture, writer_state)
    if Path(run_dir).resolve() / "workspace" != Path(capture["workspace_root"]):
        raise WorkspaceError("Wrong run directory")
    if resolution is not None:
        return _resolved_preparation(capture, run_dir, resolution, writer_state)
    source = Path(capture["source_root"])
    state = _git_state(source)
    if state.get("pending"):
        raise WorkspaceError("Destination Git writer is unfinished")
    if state.get("checkout_filters"):
        raise WorkspaceError(
            "Configured Git filters require supported explicit delivery"
        )
    integration = Path(capture["integration_path"])
    if not _git_state(integration)["clean"] or _git_state(integration).get("pending"):
        raise WorkspaceError("Resolve and commit the integration candidate first")
    current, current_content, excluded = _source_scan(source)
    _, base_content = _tree(capture["repository"], capture["input_commit"])
    base = capture["manifest"]
    integration_commit = _text(integration, "rev-parse", "HEAD")
    safe_manifest, _, excluded_integration = _scan(integration, git_ignore=True)
    if any(
        item["reason"] not in ("git_ignored", "generated_or_environment")
        for item in excluded_integration
    ):
        raise WorkspaceError("Integration contains unsafe or sensitive inputs")
    final, final_content = _tree(capture["repository"], integration_commit)
    if any(
        not _same_git(final.get(name), safe_manifest.get(name))
        for name in final.keys() | safe_manifest.keys()
    ):
        raise WorkspaceError("Integration contains excluded tracked inputs")
    final = safe_manifest
    changed = _changes(base, final)
    integrated_claims = []
    for record_path in (Path(capture["workspace_root"]) / "task-records").glob(
        "*.json"
    ):
        task_result = _read_json(record_path).get("result")
        if (
            task_result
            and not _git(
                integration,
                "merge-base",
                "--is-ancestor",
                task_result["commit"],
                integration_commit,
                check=False,
            ).returncode
        ):
            integrated_claims.extend(task_result["claims"])
    if any(not _claimed(name, integrated_claims) for name in changed):
        raise WorkspaceError("Integration changed paths outside finished task scopes")
    identifier = uuid.uuid4().hex
    deliveries = Path(capture["workspace_root"]) / "deliveries"
    deliveries.mkdir(mode=0o700, exist_ok=True)
    directory = deliveries / identifier
    directory.mkdir(mode=0o700)
    candidate = directory / "candidate"
    merged, contents, conflicts = dict(current), dict(current_content), []
    excluded_names = {row["path"] for row in excluded}
    for name in changed:
        old, ours, theirs = base.get(name), current.get(name), final.get(name)
        if name in excluded_names or any(
            name.startswith(p + "/") or p.startswith(name + "/") for p in excluded_names
        ):
            conflicts.append(name)
            continue
        if _same(ours, old) or _same(ours, theirs):
            if theirs is None:
                merged.pop(name, None)
                contents.pop(name, None)
            else:
                merged[name] = dict(theirs)
                contents[name] = final_content[name]
            continue
        if old is None or ours is None or theirs is None:
            conflicts.append(name)
            continue
        files = []
        for label, data in (
            ("ours", current_content[name]),
            ("base", base_content[name]),
            ("theirs", final_content[name]),
        ):
            path = directory / (label + "-" + str(len(files)))
            path.write_bytes(data)
            path.chmod(0o600)
            files.append(path)
        command = _git(
            capture["repository"], "merge-file", "-p", *map(str, files), check=False
        )
        mode_conflict = (
            ours["mode"] != old["mode"]
            and theirs["mode"] != old["mode"]
            and ours["mode"] != theirs["mode"]
        )
        if command.returncode or mode_conflict:
            conflicts.append(name)
        data = command.stdout if command.returncode in (0, 1) else current_content[name]
        mode = theirs["mode"] if theirs["mode"] != old["mode"] else ours["mode"]
        merged[name] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "mode": mode,
        }
        contents[name] = data
    # Directory/file conflicts are explicit, never removed recursively.
    for name in merged:
        if any(
            parent.as_posix() in merged
            for parent in PurePosixPath(name).parents
            if str(parent) != "."
        ):
            conflicts.append(name)
    if any(
        any(
            parent.as_posix() in merged
            for parent in PurePosixPath(name).parents
            if str(parent) != "."
        )
        for name in merged
    ):
        # Retain nonconflicting paths and exact three inputs separately.
        materialized = {
            name: entry for name, entry in merged.items() if name not in conflicts
        }
    else:
        materialized = merged
    _write_tree(candidate, materialized, contents)
    if _git_state(source) != state or _source_scan(source)[0] != current:
        raise WorkspaceError("Destination changed while preparing")
    branch_policy = _branch_policy(state)
    protected = bool(state.get("branch")) and (
        not branch_policy["known"]
        or state["branch"] in {"main", "master", *branch_policy["defaults"]}
    )
    mode = "patch"
    if (
        state["present"]
        and state.get("clean")
        and state.get("head")
        and state.get("branch")
    ):
        mode = "feature" if protected else "merge"
    elif protected:
        mode = "feature"
    if not _changes(current, materialized):
        mode = "nochange"
    result = {
        "version": 1,
        "id": identifier,
        "status": "conflict" if conflicts else "prepared",
        "candidate_path": str(candidate),
        "directory": str(directory),
        "mode": mode,
        "source_state": state,
        "branch_policy": branch_policy,
        "source_manifest": current,
        "relevant_input_fingerprint": _digest({"files": current, "git": state}),
        "candidate_manifest": materialized,
        "candidate_fingerprint": _digest(materialized),
        "integration_commit": integration_commit,
        "changed_paths": _changes(current, materialized),
        "task_paths": changed,
        "conflict_paths": sorted(set(conflicts)),
        "excluded": excluded,
        "result_branch": "local-workflow/" + identifier,
    }
    if not conflicts and mode in ("merge", "feature") and state.get("head"):
        result["delivery_commit"] = _delivery_history(
            capture,
            state,
            materialized,
            contents,
            result["changed_paths"],
            integration_commit,
        )
    _write_json(directory / "preparation.json", result)
    return result


def _binding(capture, prepared):
    directory = _owned(capture, prepared["directory"])
    if _read_json(directory / "preparation.json") != prepared:
        raise WorkspaceError("Preparation was changed")
    if prepared["status"] != "prepared":
        raise WorkspaceError("Delivery has unresolved conflicts")
    manifest, content, excluded = _scan(prepared["candidate_path"])
    if (
        any(
            item["reason"] not in ("git_ignored", "generated_or_environment")
            for item in excluded
        )
        or manifest != prepared["candidate_manifest"]
        or _digest(manifest) != prepared["candidate_fingerprint"]
    ):
        raise WorkspaceError("Validated candidate changed")
    if (
        _text(capture["integration_path"], "rev-parse", "HEAD")
        != prepared["integration_commit"]
    ):
        raise WorkspaceError("Integration advanced after preparation")
    return directory, content


def _authority(state):
    return {key: value for key, value in state.items() if key != "clean"}


def _restore_merge_modes(source, prepared, content, authorized):
    # Git stores executable bits only. Restore exact declared local permission
    # bits after its known checkout, including on interrupted-merge replay.
    for name in prepared["changed_paths"]:
        desired = prepared["candidate_manifest"].get(name)
        if desired is None:
            continue
        actual, _ = _file(source, name)
        if actual == desired:
            continue
        git_mode = 0o755 if desired["mode"] & 0o111 else 0o644
        if actual != {**desired, "mode": git_mode}:
            raise WorkspaceError("Merged file changed before mode restoration: " + name)
        authorized()
        _publish_file(source, name, actual, desired, content[name])


def _publish_file(source, name, before, after, content):
    # Never follow a substituted parent or overwrite an observed newer file.
    _safe_relative(name)
    target = source / name
    parent = source
    for part in PurePosixPath(name).parts[:-1]:
        parent /= part
        if not parent.exists():
            parent.mkdir(mode=0o755)
        if not stat.S_ISDIR(parent.lstat().st_mode):
            raise WorkspaceError("Delivery ancestor changed: " + name)
    observed = (
        _file(source, name)[0] if target.exists() or target.is_symlink() else None
    )
    if observed != before:
        raise WorkspaceError("Delivery preimage changed: " + name)
    if after is None:
        target.unlink()
        return
    fd, temporary = tempfile.mkstemp(prefix=".local-delivery-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            os.fchmod(stream.fileno(), after["mode"])
            stream.flush()
            os.fsync(stream.fileno())
        observed = (
            _file(source, name)[0] if target.exists() or target.is_symlink() else None
        )
        if observed != before:
            raise WorkspaceError("Delivery preimage changed: " + name)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply_delivery(
    capture: dict, prepared: dict, *, writer_state=None, authority_check=None
) -> dict:
    """Apply only a caller-validated preparation; retain interrupted effects."""
    _assert_quiescent(capture, writer_state)

    def authorized():
        if authority_check is not None and authority_check() is False:
            raise WorkspaceError("Delivery authority was cancelled or superseded")

    authorized()
    directory, content = _binding(capture, prepared)
    source = Path(capture["source_root"])
    journal_path = directory / "journal.json"
    journal = _read_json(journal_path) if journal_path.exists() else None
    state = _git_state(source)
    current, current_content, _ = _source_scan(source)
    if prepared["mode"] != "feature" and state.get("branch"):
        if _branch_policy(state) != prepared["branch_policy"]:
            raise WorkspaceError(
                "Default branch authority changed; prepare and validate again"
            )
        authorized()
    if journal is None:
        if state != prepared["source_state"] or current != prepared["source_manifest"]:
            raise WorkspaceError(
                "Relevant destination inputs changed; prepare and validate again"
            )
        effects = [
            {
                "path": name,
                "before": current.get(name),
                "after": prepared["candidate_manifest"].get(name),
            }
            for name in prepared["changed_paths"]
        ]
        authorized()
        _write_tree(
            directory / "preimages",
            {
                name: current[name]
                for name in prepared["changed_paths"]
                if name in current
            },
            current_content,
        )
        journal = {
            "id": prepared["id"],
            "status": "applying",
            "effects": effects,
            "completed": [],
            "source_state": state,
            "candidate_fingerprint": prepared["candidate_fingerprint"],
        }
        authorized()
        _write_json(journal_path, journal)
    if journal["candidate_fingerprint"] != prepared["candidate_fingerprint"]:
        raise WorkspaceError("Journal does not match candidate")
    if prepared["mode"] == "merge" and journal.get("merge_commit") == state.get("head"):
        if state.get("branch") != prepared["source_state"].get("branch") or state.get(
            "pending"
        ):
            raise WorkspaceError("Interrupted merge branch or Git operation changed")
        authorized()
        _restore_merge_modes(source, prepared, content, authorized)
        current = _source_scan(source)[0]
        if (
            current != prepared["candidate_manifest"]
            or state.get("branch") != prepared["source_state"].get("branch")
            or not state.get("clean")
            or state.get("pending")
        ):
            raise WorkspaceError("Interrupted merge changed; preserve and reconcile")
        result = journal.get("result") or {
            "status": "delivered",
            "mode": "merge",
            "commit": state["head"],
            "candidate_path": prepared["candidate_path"],
            "changed_paths": prepared["changed_paths"],
            "candidate_fingerprint": prepared["candidate_fingerprint"],
            "journal": str(journal_path),
        }
        journal.update({"status": "complete", "result": result})
        authorized()
        _write_json(journal_path, journal)
        return result
    if prepared["mode"] == "feature":
        if state != prepared["source_state"] or current != prepared["source_manifest"]:
            raise WorkspaceError(
                "Feature candidate destination changed; validate again"
            )
        if journal.get("result"):
            authorized()
            return journal["result"]
        # Default/protected branches remain untouched; the owned result is local.
        repo = capture["repository"]
        commit = prepared.get("delivery_commit") or _commit(
            repo,
            prepared["candidate_manifest"],
            content,
            [prepared["integration_commit"]],
            "Local delivery candidate",
        )
        authorized()
        _git(repo, "update-ref", "refs/heads/" + prepared["result_branch"], commit)
        if (
            _git_state(source) != prepared["source_state"]
            or _source_scan(source)[0] != prepared["source_manifest"]
        ):
            raise WorkspaceError(
                "Feature candidate destination changed during publication"
            )
        result = {
            "status": "feature_candidate",
            "candidate_path": prepared["candidate_path"],
            "branch": prepared["result_branch"],
            "repository": repo,
            "commit": commit,
            "candidate_fingerprint": prepared["candidate_fingerprint"],
        }
        authorized()
        _write_json(directory / "result.json", result)
        journal.update({"status": "complete", "result": result})
        _write_json(journal_path, journal)
        return result
    # Replay permits only exact preimages or exact intended postimages.
    expected = dict(prepared["source_manifest"])
    for effect in journal["effects"]:
        name, before, after = effect["path"], effect["before"], effect["after"]
        observed = current.get(name)
        if observed != before and observed != after:
            raise WorkspaceError(
                "Interrupted delivery conflicts with newer input: " + name
            )
        if observed == after:
            if after is None:
                expected.pop(name, None)
            else:
                expected[name] = after
    if current != expected or _authority(state) != _authority(prepared["source_state"]):
        if (
            journal.get("result")
            and current == prepared["candidate_manifest"]
            and state.get("head") == journal["result"].get("commit")
        ):
            authorized()
            return journal["result"]
        raise WorkspaceError("Relevant input changed during interrupted delivery")
    if prepared["mode"] == "merge":
        # Import only the safe task history. Existing source history stays in place.
        repo = capture["repository"]
        commit = prepared["delivery_commit"]
        authorized()
        _git(
            source,
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            repo,
            commit,
        )
        journal["merge_commit"] = commit
        authorized()
        _write_json(journal_path, journal)
        if _git_state(source) != state or _source_scan(source)[0] != current:
            raise WorkspaceError("Destination changed before Git merge")
        authorized()
        _git(source, "merge", "--ff-only", "--no-overwrite-ignore", "--no-edit", commit)
        _restore_merge_modes(source, prepared, content, authorized)
    else:
        for effect in journal["effects"]:
            authorized()
            name, after = effect["path"], effect["after"]
            target = source / name
            observed = (
                _file(source, name)[0]
                if target.exists() or target.is_symlink()
                else None
            )
            if observed != expected.get(name) or _authority(
                _git_state(source)
            ) != _authority(prepared["source_state"]):
                raise WorkspaceError("Relevant inputs changed during delivery")
            if observed != after:
                _publish_file(
                    source, name, effect["before"], after, content.get(name, b"")
                )
                if after is None:
                    expected.pop(name, None)
                else:
                    expected[name] = after
            if name not in journal["completed"]:
                journal["completed"].append(name)
            _write_json(journal_path, journal)
        commit = None
    after_state = _git_state(source)
    if _source_scan(source)[0] != prepared["candidate_manifest"]:
        raise WorkspaceError(
            "Destination changed after delivery; retained journal requires reconciliation"
        )
    if prepared["mode"] in ("patch", "nochange") and _authority(
        after_state
    ) != _authority(prepared["source_state"]):
        raise WorkspaceError("Git authority changed during patch delivery")
    if prepared["mode"] == "merge" and (
        after_state["head"] != commit
        or after_state["branch"] != state["branch"]
        or not after_state["clean"]
    ):
        raise WorkspaceError("Git delivery postconditions changed")
    if (
        after_state.get("branch")
        and _branch_policy(after_state) != prepared["branch_policy"]
    ):
        raise WorkspaceError(
            "Default branch authority changed during delivery; reconcile the retained journal"
        )
    result = {
        "status": "delivered",
        "mode": prepared["mode"],
        "commit": commit,
        "candidate_path": prepared["candidate_path"],
        "changed_paths": prepared["changed_paths"],
        "candidate_fingerprint": prepared["candidate_fingerprint"],
        "journal": str(journal_path),
    }
    journal.update({"status": "complete", "result": result})
    authorized()
    _write_json(journal_path, journal)
    authorized()
    _write_json(directory / "result.json", result)
    return result
