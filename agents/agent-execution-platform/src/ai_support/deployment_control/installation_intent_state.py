"""Protected reservation state and private original publication; no reset API."""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import stat
import uuid
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.inputs import LocalOperatorError, parent_descriptor, protected_read

LIMIT = 32_768


class IntentError(ValueError):
    def __init__(self):
        super().__init__("installation_intent_unavailable")


def require(condition):
    if not condition:
        raise IntentError()


def protected(path, limit=LIMIT):
    try:
        return protected_read(path, limit)
    except (LocalOperatorError, OSError):
        raise IntentError() from None


def text(value):
    require(type(value) is str and 1 <= len(value) <= 512)
    require(all(ord(char) >= 32 and ord(char) != 127 for char in value))
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise IntentError() from None
    return value


def digest(value, length=64):
    require(type(value) is str and re.fullmatch("[0-9a-f]{" + str(length) + "}", value))
    return value


def target_key(intent):
    return hashlib.sha256(
        canonical_json(
            [text(intent[k]) for k in ("cluster_uid", "release_namespace", "release_name")]
        )
    ).hexdigest()


def _parts(value):
    text(value)
    parts = value.split("/")
    require(len(parts) <= 8)
    for part in parts:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", part))
        require(".." not in part and not part.endswith((".lock", ".")))
    return value


def validate(raw, root, key):
    try:
        value = strict_json(raw, max_bytes=LIMIT)
        require(
            type(value) is dict
            and set(value)
            == {
                "format",
                "custody_directory",
                "intent",
                "repository",
                "transport",
                "expected_head",
                "candidate_commit",
                "phase",
                "witness",
            }
        )
        require(raw == canonical_json(value))
        require(value["format"] == "aep.installation-reservation.v3")
        require(value["custody_directory"] == str(root))
        location = value["witness"]
        require(
            type(location) is dict
            and set(location)
            == {"storage_binding_id", "endpoint_url", "region", "bucket", "namespace", "ca_sha256"}
        )
        for name, maximum in (
            ("storage_binding_id", 128),
            ("endpoint_url", 2048),
            ("region", 64),
            ("bucket", 63),
            ("namespace", 256),
        ):
            item = location[name]
            require(type(item) is str and 1 <= len(item) <= maximum)
            require(all(33 <= ord(char) <= 126 for char in item))
        digest(location["ca_sha256"])
        intent = value["intent"]
        require(
            type(intent) is dict
            and set(intent)
            == {
                "installation_id",
                "operation_id",
                "created_at",
                "cluster_uid",
                "deployment_id",
                "environment_id",
                "release_namespace",
                "release_name",
                "control_namespace",
                "source_revision",
                "release_sha256",
                "configuration_sha256",
                "owner",
                "recovery_references",
            }
        )
        for name, item in intent.items():
            if name != "recovery_references":
                text(item)
        for name in ("installation_id", "operation_id"):
            require(str(uuid.UUID(intent[name])) == intent[name])
        for name in ("release_namespace", "release_name", "control_namespace"):
            require(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", intent[name]))
        require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", intent["source_revision"]))
        for name in ("release_sha256", "configuration_sha256"):
            digest(intent[name])
        require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", intent["created_at"]))
        created = datetime.fromisoformat(intent["created_at"])
        require(1970 <= created.year <= 2100)
        require(intent["owner"] in ("helm", "flux"))
        refs = intent["recovery_references"]
        require(type(refs) is list and 1 <= len(refs) <= 8)
        for item in refs:
            text(item)
        require(len(set(refs)) == len(refs))
        require(target_key(intent) == digest(key))
        repo = value["repository"]
        require(type(repo) is dict and set(repo) == {"url", "ref", "prefix"})
        url = urlsplit(text(repo["url"]))
        require(url.scheme == "https" and url.hostname and url.port != 0)
        require(not url.username and not url.password and not url.query and not url.fragment)
        require(url.path.startswith("/") and not any(c in repo["url"] for c in ("\\", "%", " ")))
        _parts(url.path[1:])
        require(repo["ref"].startswith("refs/heads/"))
        _parts(repo["ref"][11:])
        _parts(repo["prefix"])
        transport = value["transport"]
        require(
            type(transport) is dict
            and set(transport)
            == {
                "git_executable",
                "git_exec_path",
                "ca_file",
                "credential_file",
                "ca_sha256",
            }
        )
        digest(transport["ca_sha256"])
        for name in ("git_executable", "git_exec_path", "ca_file", "credential_file"):
            path = transport[name]
            text(path)
            require(Path(path).is_absolute() and ".." not in Path(path).parts)
        digest(value["expected_head"], 40)
        require(value["expected_head"] != "0" * 40)
        require(value["phase"] in ("bound", "prepared", "dispatched", "observed"))
        if value["phase"] == "bound":
            require(value["candidate_commit"] is None)
        else:
            digest(value["candidate_commit"], 40)
        return value
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeError, RecursionError):
        raise IntentError() from None


def _private(info, *, directory=False):
    require((stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode))
    require(info.st_uid == os.geteuid() and not info.st_mode & 0o077)
    if not directory:
        require(info.st_nlink == 1)


class _State:
    def __init__(self, root, key, parent, lock):
        self.root, self.key, self.parent, self.lock = root, key, parent, lock
        self.path = root / (key + ".json")
        self.raw = protected(self.path)
        self.value = validate(self.raw, root, key)

    def update(self, phase, candidate):
        old = self.value
        require(
            (old["phase"], phase)
            in {
                ("bound", "prepared"),
                ("prepared", "dispatched"),
                ("dispatched", "observed"),
            }
        )
        require(old["candidate_commit"] in (None, candidate))
        require(protected(self.path) == self.raw)
        bound = os.stat(self.key + ".lock", dir_fd=self.parent, follow_symlinks=False)
        held = os.fstat(self.lock)
        require((bound.st_dev, bound.st_ino) == (held.st_dev, held.st_ino))
        value = dict(old, phase=phase, candidate_commit=candidate)
        raw = canonical_json(value)
        validate(raw, self.root, self.key)
        temporary = ".intent-" + uuid.uuid4().hex
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=self.parent,
        )
        try:
            with os.fdopen(fd, "wb", closefd=False) as stream:
                require(stream.write(raw) == len(raw))
                stream.flush()
                os.fsync(fd)
            os.replace(temporary, self.path.name, src_dir_fd=self.parent, dst_dir_fd=self.parent)
            os.fsync(self.parent)
            self.raw, self.value = raw, value
        finally:
            os.close(fd)
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=self.parent)


@contextmanager
def original_state(root, key):
    """No mkdir, create, reset or recovery inference from an empty directory.

    Owner-only filesystem custody is assumed, including stable parent names.
    It does not defend against the owner restoring valid old snapshots.
    """
    require(isinstance(root, Path) and root.is_absolute() and root == root.resolve())
    digest(key)
    try:
        with parent_descriptor(root / (key + ".json")) as (parent, _):
            _private(os.fstat(parent), directory=True)
            lock = os.open(key + ".lock", os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                _private(os.fstat(lock))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield _State(root, key, parent, lock)
            finally:
                os.close(lock)
    except (OSError, LocalOperatorError):
        raise IntentError() from None


def _same_original(current, expected):
    require(
        {
            name: value
            for name, value in current.items()
            if name not in {"phase", "candidate_commit"}
        }
        == {
            name: value
            for name, value in expected.items()
            if name not in {"phase", "candidate_commit"}
        }
    )


def _initial_preflight(root, key, raw):
    """Inspect original state without creating a lock or a replacement attempt."""
    require(isinstance(root, Path) and root.is_absolute() and root == root.resolve())
    expected = validate(raw, root, key)
    require(expected["phase"] == "bound" and expected["candidate_commit"] is None)
    try:
        with parent_descriptor(root / (key + ".json")) as (parent, _):
            _private(os.fstat(parent), directory=True)
            present = []
            for name in (key + ".lock", key + ".json"):
                try:
                    os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    present.append(False)
                else:
                    present.append(True)
        if not any(present):
            return
        require(all(present))
        with original_state(root, key) as state:
            _same_original(state.value, expected)
    except (OSError, LocalOperatorError):
        raise IntentError() from None


def _publish_initial(root, key, raw):
    """Issuer-only exclusive publication; any partial creation remains unresolved.

    The separately entrusted issuer establishes authority before calling here.
    Matching existing phases remain unchanged. Never remove the original lock.
    """
    _initial_preflight(root, key, raw)
    expected = validate(raw, root, key)
    try:
        with parent_descriptor(root / (key + ".json")) as (parent, name):
            _private(os.fstat(parent), directory=True)
            try:
                lock = os.open(
                    key + ".lock",
                    os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK,
                    0o600,
                    dir_fd=parent,
                )
            except FileExistsError:
                with original_state(root, key) as state:
                    _same_original(state.value, expected)
                return
            try:
                _private(os.fstat(lock))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.fsync(lock)
                os.fsync(parent)
                held = os.fstat(lock)
                bound = os.stat(key + ".lock", dir_fd=parent, follow_symlinks=False)
                require((held.st_dev, held.st_ino) == (bound.st_dev, bound.st_ino))
                fd = os.open(
                    name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
                )
                try:
                    with os.fdopen(fd, "wb", closefd=False) as stream:
                        require(stream.write(raw) == len(raw))
                        stream.flush()
                        os.fsync(fd)
                    os.fsync(parent)
                    require(protected(root / name) == raw)
                finally:
                    os.close(fd)
            finally:
                os.close(lock)
    except (OSError, LocalOperatorError):
        raise IntentError() from None
