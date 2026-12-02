"""Prospective private recovery codec; no retention, deletion or admission authority.

The caller owns run identity, eligibility, quiescence and continued source ownership.
Reserve/journal opaque attempt IDs, call ``prepare_attempt``, and journal its full
returned intent before ``capture`` or ``recover`` with required ``expected_intent``.
Preparation creates private metadata only and rejects existing IDs. The mutators
execute data writes once; started attempts can only rederive complete artifacts
and exclusively publish a missing terminal proof. Partial data is never replayed.
``observe_attempt`` is read-only; its lock observation is not future authority.
Keep complete proofs independently and use strict verification once journaled.
``verify_capture`` and ``verify_recovery`` recheck independently held proofs
without writes or original-source access. Retain both pre/post-removal quarantines
for those readers. Capture disk preflight accounts for the archive plus two such
copies; each recovery separately checks current free space. This is not a reserve.

Limits are deliberately aggregate: 100,000 filesystem entries PLUS Git objects,
4 GiB logical bytes AND stored payload bytes, 16 MiB metadata/index, and 120 seconds
per Git command. HEAD-reachable objects, valid index cache-tree closures and
index/resolve-undo blobs count. Raw sparse indexes are explicitly unsupported;
the original in-place retention remains untouched and charged by its owner.
Failures retain the input and any private partial output; there is no GC/replay
overwrite API. Hashes provide integrity, not encryption. No recovered code runs.
The integration owner separately enforces eight prepared attempts, 32 GiB stored
and allocated retention, and 800,000 retained entries across every partial/orphan
and healthy stage. These ceilings grant neither repair attempts nor spending.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import time

from workflow_process import OwnedProcessGroup

MAX_ENTRIES = 100_000
MAX_BYTES = 4 * 1024**3
MAX_METADATA = 16 * 1024**2
MAX_SECONDS = 120
STORE = "protected-recovery-v1"
CAPTURE_SCHEMA = "workflow/protected-archive-capture-v1"
RECOVERY_SCHEMA = "workflow/protected-archive-recovery-v1"
INTENT_SCHEMA = "workflow/protected-archive-attempt-v1"
STARTED_SCHEMA = "workflow/protected-archive-started-v1"
OBSERVATION_SCHEMA = "workflow/protected-archive-observation-v1"
MANIFEST_SCHEMA = "workflow/protected-archive-manifest-v1"
PAYLOADS = ("tree.bin", "index.bin", "staged.patch", "history.pack")
HEX = re.compile(r"[0-9a-f]{64}\Z")
OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_ACTIVITY = ContextVar("protected_archive_activity", default=None)


class ArchiveError(RuntimeError):
    """Fixed diagnostic only: never include source names, link text or bytes."""

    code = "PROTECTED_ARCHIVE_INCOMPLETE"


class ArchiveBusy(ArchiveError):
    """The verified existing attempt lock is held by another operation."""

    code = "PROTECTED_ARCHIVE_BUSY"


class PartialAttempt(ArchiveError):
    """Immutable incomplete attempt; only the owner may select a fresh ID."""

    code = "PROTECTED_ARCHIVE_PARTIAL"


def _fail(message):
    raise ArchiveError(message)


def _public(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (OSError, ValueError, TypeError, KeyError, UnicodeError,
                subprocess.SubprocessError, RecursionError):
            raise ArchiveError("protected archive operation could not complete") from None
    return guarded


def _json(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    if len(data) > MAX_METADATA:
        _fail("protected archive metadata exceeds its bound")
    return data


def _digest(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_nlink,
            st.st_size, st.st_mtime_ns, st.st_ctime_ns)


@contextmanager
def _directory(path, *, private=False):
    """Pin every path component without following even ancestor symlinks."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        _fail("protected archive requires absolute canonical paths")
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or (private and stat.S_IMODE(st.st_mode) != 0o700):
            _fail("protected archive directory ownership or mode is unsafe")
        yield fd
    finally:
        os.close(fd)


def _mkdir(fd, name, *, exist=False):
    try:
        os.mkdir(name, 0o700, dir_fd=fd)
    except FileExistsError:
        if not exist:
            _fail("protected archive output already exists")
    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
    st = os.fstat(child)
    if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
        os.close(child)
        _fail("protected archive directory ownership or mode is unsafe")
    os.fsync(fd)
    return child


@contextmanager
def _store(run_root, archive_id, *, create=False, binding_device=None):
    if not isinstance(archive_id, str) or HEX.fullmatch(archive_id) is None:
        _fail("protected archive identifier is invalid")
    with _directory(run_root, private=True) as run_fd:
        st = os.fstat(run_fd)
        current_device = st.st_dev
        # The recorded device is the original binding's namespace, not a
        # permanent volume identifier. Keep the original path/root inode and
        # proof bytes; use current device numbers only for this operation.
        binding = _digest({"root": os.fsencode(run_root).hex(),
                           "dev": current_device if binding_device is None else binding_device,
                           "ino": st.st_ino})
        if create:
            store_fd = _mkdir(run_fd, STORE, exist=True)
        else:
            store_fd = os.open(STORE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=run_fd)
        try:
            st = os.fstat(store_fd)
            if (st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700
                    or st.st_dev != current_device):
                _fail("protected archive store ownership or mode is unsafe")
            yield store_fd, binding
        finally:
            os.close(store_fd)


@contextmanager
def _file(fd, name, *, create=False, limit=MAX_BYTES, private=True):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    flags |= os.O_WRONLY | os.O_CREAT | os.O_EXCL if create else os.O_RDONLY
    child = os.open(name, flags, 0o600, dir_fd=fd)
    try:
        st = os.fstat(child)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                or st.st_size > limit or (private and stat.S_IMODE(st.st_mode) != 0o600)):
            _fail("protected archive requires bounded owned single-link files")
        with os.fdopen(child, "wb" if create else "rb", closefd=False) as stream:
            yield stream, st
            if create:
                stream.flush()
                os.fsync(child)
                current = os.fstat(child)
                if (current.st_uid != os.getuid() or current.st_nlink != 1
                        or (private and stat.S_IMODE(current.st_mode) != 0o600)
                        or _identity(current) != _identity(os.stat(name, dir_fd=fd, follow_symlinks=False))):
                    _fail("protected archive output changed during creation")
            elif (_identity(st) != _identity(os.fstat(child))
                  or _identity(st) != _identity(os.stat(name, dir_fd=fd, follow_symlinks=False))):
                _fail("protected archive file changed during observation")
    finally:
        os.close(child)


def _read(fd, name, *, limit=MAX_METADATA):
    with _file(fd, name, limit=limit) as (stream, _):
        data = stream.read(limit + 1)
    if len(data) > limit:
        _fail("protected archive metadata exceeds its bound")
    return data


def _write(fd, name, data):
    with _file(fd, name, create=True) as (stream, _):
        stream.write(data)
    os.fsync(fd)


def _hash_file(fd, name):
    value = hashlib.sha256()
    count = 0
    with _file(fd, name) as (stream, st):
        while chunk := stream.read(65536):
            count += len(chunk)
            if count > MAX_BYTES:
                _fail("protected archive payload exceeds its bound")
            value.update(chunk)
        if count != st.st_size:
            _fail("protected archive payload changed")
    return {"sha256": value.hexdigest(), "bytes": count}


def _exists(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _attempt_path(run_root, intent):
    common = {"schema", "kind", "archive_id", "run_binding", "lock_identity", "authority"}
    kind = intent.get("kind")
    extra = {"source"} if kind == "capture" else {"recovery_id", "capture_proof"}
    if (kind not in {"capture", "recovery"} or set(intent) != common | extra
            or intent["schema"] != INTENT_SCHEMA or intent["authority"] != "diagnostic-only"
            or HEX.fullmatch(intent["archive_id"]) is None
            or set(intent["lock_identity"]) != {"device", "inode"}
            or any(type(v) is not int or v < 0 for v in intent["lock_identity"].values())):
        _fail("protected archive expected attempt identity is malformed")
    if kind == "capture":
        source = intent["source"]
        if (set(source) != {"worktree", "expected_head"} or not Path(source["worktree"]).is_absolute()
                or OID.fullmatch(source["expected_head"].encode()) is None):
            _fail("protected archive source intent is malformed")
        return Path(run_root) / STORE / intent["archive_id"]
    if HEX.fullmatch(intent["recovery_id"]) is None:
        _fail("protected archive recovery identifier is invalid")
    return Path(run_root) / STORE / "quarantines" / intent["recovery_id"]


@contextmanager
def _attempt(run_root, expected_intent):
    """Existing inode only; every Git descendant keeps this flock descriptor."""
    target = _attempt_path(run_root, expected_intent)
    with _store(run_root, expected_intent["archive_id"],
                binding_device=expected_intent["lock_identity"]["device"]) as (store_fd, binding):
        if binding != expected_intent["run_binding"]:
            _fail("protected archive attempt run binding differs")
        with _directory(target, private=True) as fd:
            with _file(fd, "activity.lock", limit=0) as (lock, st):
                if (st.st_ino != expected_intent["lock_identity"]["inode"]
                        or st.st_dev != os.fstat(store_fd).st_dev):
                    _fail("protected archive activity lock was replaced")
                try:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ArchiveBusy("protected archive attempt still has an active owner") from None
                token = _ACTIVITY.set(lock.fileno())
                try:
                    if _read(fd, "intent.json") != _json(expected_intent):
                        _fail("protected archive attempt intent differs")
                    yield fd, target
                finally:
                    _ACTIVITY.reset(token)
                    # Close only this process's reference. LOCK_UN would unlock
                    # the shared open-file description even while an inherited
                    # Git writer survives an unproven cleanup or owner crash.


@_public
def prepare_attempt(*, run_root, kind, archive_id, source=None, recovery_id=None, expected_capture_proof=None):
    """Create metadata only; the owner journals returned intent before data work."""
    run_root = Path(run_root)
    if kind == "capture":
        if (recovery_id is not None or expected_capture_proof is not None or not isinstance(source, dict)
                or set(source) != {"worktree", "expected_head"}
                or not Path(source["worktree"]).is_absolute()
                or OID.fullmatch(source["expected_head"].encode()) is None):
            _fail("protected archive capture preparation is malformed")
        with _directory(source["worktree"]):
            pass
    elif kind == "recovery":
        if (source is not None or not isinstance(recovery_id, str) or HEX.fullmatch(recovery_id) is None
                or not isinstance(expected_capture_proof, dict)):
            _fail("protected archive recovery preparation is malformed")
        verify_capture(run_root=run_root, archive_id=archive_id, expected_proof=expected_capture_proof)
    else:
        _fail("protected archive attempt kind is unsupported")
    with _store(run_root, archive_id, create=True) as (store_fd, binding):
        _space(store_fd, MAX_METADATA)
        if kind == "capture":
            fd = _mkdir(store_fd, archive_id)
        else:
            parent = _mkdir(store_fd, "quarantines", exist=True)
            try:
                fd = _mkdir(parent, recovery_id)
            finally:
                os.close(parent)
        try:
            _write(fd, "activity.lock", b"")
            with _file(fd, "activity.lock", limit=0) as (lock, st):
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                intent = {"schema": INTENT_SCHEMA, "kind": kind, "archive_id": archive_id,
                          "run_binding": binding, "lock_identity": {"device": st.st_dev, "inode": st.st_ino},
                          "authority": "diagnostic-only"}
                if kind == "capture":
                    intent["source"] = dict(source)
                else:
                    intent.update(recovery_id=recovery_id, capture_proof=expected_capture_proof)
                _write(fd, "intent.json", _json(intent))
                return intent
        finally:
            os.close(fd)


def _started_record(intent):
    return {"schema": STARTED_SCHEMA, "intent_sha256": _digest(intent), "kind": intent["kind"]}


def _require_started(fd, intent):
    """Read-only authentication of the exact immutable data-start binding."""
    if _read(fd, "started.json") != _json(_started_record(intent)):
        _fail("protected archive started binding differs")


def _start(fd, intent):
    if _exists(fd, "started.json"):
        _require_started(fd, intent)
        return False
    if set(os.listdir(fd)) != {"intent.json", "activity.lock"}:
        _fail("protected archive unstarted attempt has conflicting artifacts")
    _write(fd, "started.json", _json(_started_record(intent)))
    return True


def _git(repo, *args, data=None, input_file=None, sink=None, limit=MAX_METADATA):
    """Bounded pipes, fixed diagnostics, no hooks, lazy fetch, filters or aliases."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull,
               GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
               LC_ALL="C")
    command = ["git", "--no-pager", "-c", "core.hooksPath=" + os.devnull,
               "-c", "core.fsmonitor=false", "-c", "core.attributesFile=" + os.devnull,
               "-c", "protocol.allow=never", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
               "-c", "diff.algorithm=myers", "-c", "diff.indentHeuristic=false",
               "-c", "diff.orderFile=" + os.devnull, *args]
    group = OwnedProcessGroup()
    process = None
    result = bytearray()
    deadline = time.monotonic() + MAX_SECONDS
    count = offset = 0
    try:
        process = subprocess.Popen(command, cwd=repo, env=env,
                                   stdin=input_file if input_file is not None else (
                                       subprocess.PIPE if data else subprocess.DEVNULL),
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   process_group=group.id, umask=0o077,
                                   pass_fds=() if _ACTIVITY.get() is None else (_ACTIVITY.get(),))
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            if data:
                os.set_blocking(process.stdin.fileno(), False)
                selector.register(process.stdin, selectors.EVENT_WRITE)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _fail("protected archive Git operation exceeded its bound")
                for key, _ in selector.select(remaining):
                    if key.fileobj is process.stdin:
                        try:
                            offset += os.write(process.stdin.fileno(), data[offset:offset + 65536])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            _fail("protected archive Git input was not consumed")
                        if offset == len(data):
                            selector.unregister(process.stdin)
                            process.stdin.close()
                        continue
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        selector.unregister(process.stdout)
                        continue
                    count += len(chunk)
                    if count > limit:
                        _fail("protected archive Git output exceeds its bound")
                    if sink is None:
                        result.extend(chunk)
                    else:
                        sink(chunk)
        if process.wait(timeout=max(0.001, deadline - time.monotonic())):
            _fail("protected archive Git operation failed")
        return bytes(result)
    finally:
        # The canonical group owner raises if cleanup cannot be established.
        try:
            group.close(grace=0)
        finally:
            if process is not None:
                process.wait(timeout=5)
                process.stdout.close()
                if process.stdin is not None:
                    process.stdin.close()
            group.verify_absent()


def _walk(root, sink=None, *, device_namespace=None):
    """Logical manifest and separate inode fingerprint; never follow symlinks."""
    rows = []
    identities = []
    total = metadata = 0
    deadline = time.monotonic() + MAX_SECONDS

    def visit(parent, name, relative):
        nonlocal total, metadata
        if time.monotonic() > deadline or len(rows) >= MAX_ENTRIES:
            _fail("protected archive tree observation exceeds its bound")
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if before.st_uid != os.getuid():
            _fail("protected archive source ownership is unsafe")
        row = {"path": base64.b64encode(os.fsencode(relative)).decode(),
               "mode": stat.S_IMODE(before.st_mode)}
        rows.append(row)
        identity = _identity(before)
        if device_namespace is not None and identity[0] == device_namespace[0]:
            identity = (device_namespace[1], *identity[1:])
        identities.append(identity)
        if stat.S_ISDIR(before.st_mode):
            row["kind"] = "directory"
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                if _identity(before) != _identity(os.fstat(child)):
                    _fail("protected archive source changed")
                names = []
                with os.scandir(child) as entries:
                    for entry in entries:
                        if entry.name == ".git":
                            if not relative:
                                continue
                            _fail("nested Git prevents protected archive")
                        names.append(entry.name)
                        if len(names) + len(rows) > MAX_ENTRIES:
                            _fail("protected archive tree entries exceed their bound")
                for item in sorted(names, key=os.fsencode):
                    visit(child, item, relative + "/" + item if relative else item)
                if _identity(before) != _identity(os.fstat(child)):
                    _fail("protected archive source changed")
            finally:
                os.close(child)
        elif stat.S_ISREG(before.st_mode):
            row.update(kind="file", offset=total, size=before.st_size)
            value = hashlib.sha256()
            count = 0
            with _file(parent, name, private=False) as (stream, opened):
                if _identity(before) != _identity(opened):
                    _fail("protected archive source changed")
                while chunk := stream.read(65536):
                    count += len(chunk)
                    total += len(chunk)
                    if total > MAX_BYTES:
                        _fail("protected archive tree bytes exceed their bound")
                    value.update(chunk)
                    if sink:
                        sink(chunk)
            if count != before.st_size:
                _fail("protected archive source changed")
            row["sha256"] = value.hexdigest()
        elif stat.S_ISLNK(before.st_mode) and before.st_nlink == 1:
            target = os.fsencode(os.readlink(name, dir_fd=parent))
            row.update(kind="symlink", target=base64.b64encode(target).decode())
        else:
            _fail("special file or hardlink prevents protected archive")
        if _identity(before) != _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)):
            _fail("protected archive source changed")
        metadata += len(_json(row))
        if metadata > MAX_METADATA:
            _fail("protected archive tree metadata exceeds its bound")

    with _directory(root) as fd:
        visit(fd, ".", "")
    return rows, _digest(identities), total


def _index_tree_roots(raw, algorithm):
    """Locate TREE roots without changing raw v2/v3/v4 indexes or expanding sparse entries.

    Git's index-format contract defines the fixed entry prefix, v4 name-prefix
    encoding, and length-delimited extensions. Only TREE contains additional
    ordinary-index object roots; REUC blobs come from Git's ls-files parser.
    """
    hash_size = hashlib.new(algorithm).digest_size
    end = len(raw) - hash_size
    if (len(raw) > MAX_METADATA or end < 12 or raw[:4] != b"DIRC"
            or (raw[end:] != bytes(hash_size)
                and hashlib.new(algorithm, raw[:end]).digest() != raw[end:])):
        _fail("protected archive raw index integrity failed")
    version = int.from_bytes(raw[4:8], "big")
    count = int.from_bytes(raw[8:12], "big")
    if version not in {2, 3, 4} or count > MAX_ENTRIES:
        _fail("protected archive index version or entry bound is unsupported")
    offset = 12
    for _ in range(count):
        start = offset
        fixed = 40 + hash_size + 2
        if offset + fixed > end:
            _fail("protected archive raw index entry is truncated")
        mode = int.from_bytes(raw[offset + 24:offset + 28], "big")
        if stat.S_IFMT(mode) == stat.S_IFDIR:
            _fail("raw sparse index prevents protected archive")
        flags = int.from_bytes(raw[offset + fixed - 2:offset + fixed], "big")
        offset += fixed
        if flags & 0x4000:
            if version == 2 or offset + 2 > end:
                _fail("protected archive extended index entry is malformed")
            offset += 2
        if version == 4:
            for _ in range(10):
                if offset >= end:
                    _fail("protected archive index name prefix is truncated")
                value = raw[offset]
                offset += 1
                if not value & 0x80:
                    break
            else:
                _fail("protected archive index name prefix exceeds its bound")
        nul = raw.find(b"\0", offset, end)
        if nul < 0:
            _fail("protected archive index name is truncated")
        offset = nul + 1
        if version != 4:
            offset = start + ((offset - start + 7) // 8) * 8
            if offset > end or any(raw[nul:offset]):
                _fail("protected archive index padding is malformed")
    roots = set()
    extensions = set()
    while offset < end:
        if offset + 8 > end:
            _fail("protected archive index extension is truncated")
        signature = raw[offset:offset + 4]
        size = int.from_bytes(raw[offset + 4:offset + 8], "big")
        offset += 8
        stop = offset + size
        if stop > end or signature in extensions:
            _fail("protected archive index extension is malformed")
        extensions.add(signature)
        if signature == b"sdir":
            _fail("raw sparse index prevents protected archive")
        if signature == b"link":
            _fail("split index prevents protected archive")
        if signature == b"TREE":
            pending = 1
            nodes = 0
            while offset < stop:
                nul = raw.find(b"\0", offset, stop)
                newline = raw.find(b"\n", nul + 1, stop) if nul >= 0 else -1
                if nul < 0 or newline < 0 or newline - nul > 32 or not pending:
                    _fail("protected archive cache-tree entry is malformed")
                component = raw[offset:nul]
                fields = raw[nul + 1:newline].split(b" ")
                if (len(fields) != 2 or not re.fullmatch(rb"(?:-1|[0-9]+)", fields[0])
                        or not fields[1].isdigit() or (nodes == 0 and component)
                        or (nodes > 0 and (not component or b"/" in component))):
                    _fail("protected archive cache-tree entry is malformed")
                entries, children = int(fields[0]), int(fields[1])
                nodes += 1
                pending += children - 1
                if entries > MAX_ENTRIES or children > MAX_ENTRIES or pending > MAX_ENTRIES or nodes > MAX_ENTRIES:
                    _fail("protected archive cache-tree entries exceed their bound")
                offset = newline + 1
                if entries >= 0:
                    if offset + hash_size > stop:
                        _fail("protected archive cache-tree object is truncated")
                    roots.add(raw[offset:offset + hash_size].hex().encode())
                    offset += hash_size
            if pending:
                _fail("protected archive cache-tree structure is incomplete")
        offset = stop
    return roots


def _source(worktree, expected_head):
    head = _git(worktree, "rev-parse", "--verify", "HEAD^{commit}").strip()
    if OID.fullmatch(head) is None or head.decode() != expected_head:
        _fail("protected archive source HEAD changed")
    if _git(worktree, "rev-parse", "--is-shallow-repository").strip() != b"false":
        _fail("protected archive requires complete reachable history")
    if _git(worktree, "rev-parse", "--shared-index-path").strip():
        _fail("split index prevents protected archive")
    if _git(worktree, "ls-files", "--unmerged", "-z"):
        _fail("unmerged index prevents protected archive")
    index_path = Path(os.fsdecode(_git(worktree, "rev-parse", "--git-path", "index").rstrip(b"\n")))
    if not index_path.is_absolute():
        index_path = Path(worktree) / index_path
    with _directory(index_path.parent) as fd:
        with _file(fd, index_path.name, private=False, limit=MAX_METADATA) as (stream, st):
            raw_index = stream.read(MAX_METADATA + 1)
            index_identity = _identity(st)
    if len(raw_index) > MAX_METADATA:
        _fail("protected archive index exceeds its bound")
    algorithm = "sha1" if len(head) == 40 else "sha256"
    tree_ids = _index_tree_roots(raw_index, algorithm)
    staged = _git(worktree, "ls-files", "--stage", "--resolve-undo", "-z")
    blob_ids = set()
    for row in filter(None, staged.split(b"\0")):
        fields = row.split(b"\t", 1)[0].split()
        if (len(fields) != 3 or fields[0] not in {b"100644", b"100755", b"120000"}
                or fields[2] not in {b"0", b"1", b"2", b"3"} or OID.fullmatch(fields[1]) is None):
            _fail("unsupported index prevents protected archive")
        blob_ids.add(fields[1])
    reachable = _git(worktree, "rev-list", "--objects", "--no-object-names", "--stdin",
                     data=b"\n".join([head, *sorted(tree_ids)]) + b"\n").splitlines()
    if len(reachable) > MAX_ENTRIES or any(OID.fullmatch(oid) is None for oid in reachable):
        _fail("protected archive history exceeds its bound")
    ordered = sorted(set(reachable) | blob_ids)
    if len(ordered) > MAX_ENTRIES:
        _fail("protected archive objects exceed their bound")
    return {"head": head.decode(), "object_format": algorithm,
            "index": raw_index, "index_identity": index_identity, "staged_sha256": hashlib.sha256(staged).hexdigest(),
            "oids": ordered, "blob_ids": blob_ids, "tree_ids": tree_ids}


def _objects(repo, source):
    """Validate every raw object OID and content in a bounded batch stream."""
    ordered = source["oids"]
    result = []
    header = bytearray()
    remaining = None
    object_hash = content_hash = None
    current = None
    need_newline = False
    total = 0

    def consume(chunk):
        nonlocal remaining, object_hash, content_hash, current, need_newline, total
        offset = 0
        while offset < len(chunk):
            if need_newline:
                if chunk[offset] != 10:
                    _fail("protected archive object stream is malformed")
                result.append(current)
                need_newline = False
                remaining = None
                offset += 1
            elif remaining is None:
                end = chunk.find(b"\n", offset)
                stop = len(chunk) if end < 0 else end
                header.extend(chunk[offset:stop])
                if len(header) > 128:
                    _fail("protected archive object header exceeds its bound")
                offset = stop
                if end < 0:
                    continue
                offset += 1
                fields = bytes(header).split()
                header.clear()
                if (len(result) >= len(ordered) or len(fields) != 3
                        or fields[0] != ordered[len(result)]
                        or fields[1] not in {b"blob", b"tree", b"commit", b"tag"}
                        or not fields[2].isdigit()):
                    _fail("protected archive object is missing or malformed")
                if fields[0] in source["blob_ids"] and fields[1] != b"blob":
                    _fail("protected archive index object is not a blob")
                if fields[0] in source["tree_ids"] and fields[1] != b"tree":
                    _fail("protected archive cache-tree object is not a tree")
                remaining = int(fields[2])
                total += remaining
                if total > MAX_BYTES:
                    _fail("protected archive history bytes exceed their bound")
                object_hash = hashlib.new(source["object_format"], fields[1] + b" " + fields[2] + b"\0")
                content_hash = hashlib.sha256()
                current = {"oid": fields[0].decode(), "kind": fields[1].decode(), "bytes": remaining}
            else:
                size = min(remaining, len(chunk) - offset)
                part = memoryview(chunk)[offset:offset + size]
                object_hash.update(part)
                content_hash.update(part)
                offset += size
                remaining -= size
            if remaining == 0 and not need_newline:
                if object_hash.hexdigest() != current["oid"]:
                    _fail("protected archive object integrity failed")
                current["sha256"] = content_hash.hexdigest()
                need_newline = True

    _git(repo, "cat-file", "--batch", data=b"\n".join(ordered) + b"\n", sink=consume,
         limit=MAX_BYTES + MAX_ENTRIES * 128)
    if remaining is not None or header or need_newline or len(result) != len(ordered):
        _fail("protected archive object stream is incomplete")
    _json(result)
    return result, total


def _patch(repo, head, sink=None):
    return _git(repo, "diff", "--cached", "--binary", "--full-index", "--no-ext-diff",
                "--no-textconv", "--no-renames", "--no-color", "--src-prefix=a/", "--dst-prefix=b/",
                head, "--", sink=sink, limit=MAX_BYTES)


def _space(fd, required):
    values = os.fstatvfs(fd)
    if values.f_bavail * values.f_frsize < required:
        _fail("protected archive has insufficient capture and recovery storage")


def _account(rows, objects, tree_bytes, index_bytes, patch_bytes=0):
    entries = len(rows) + len(objects)
    link_bytes = sum(len(base64.b64decode(row["target"])) for row in rows if row["kind"] == "symlink")
    logical = tree_bytes + index_bytes + patch_bytes + link_bytes + sum(obj["bytes"] for obj in objects)
    if entries > MAX_ENTRIES or logical > MAX_BYTES:
        _fail("protected archive combined filesystem and Git bounds exceeded")
    return {"filesystem_entries": len(rows), "git_objects": len(objects),
            "combined_entries": entries, "logical_bytes": logical}


def _measure(operation):
    value = hashlib.sha256()
    count = 0

    def consume(chunk):
        nonlocal count
        value.update(chunk)
        count += len(chunk)

    operation(consume)
    return {"sha256": value.hexdigest(), "bytes": count}


def _pack(repo, source, sink):
    _git(repo, "pack-objects", "--stdout", "--no-reuse-delta", "--no-reuse-object",
         "--window=0", "--compression=0", "--threads=1",
         data=b"\n".join(source["oids"]) + b"\n", sink=sink, limit=MAX_BYTES)


def _capture_record(intent, manifest, encoded, source, tree_identity):
    stored = sum(row["bytes"] for row in manifest["payloads"].values()) + len(encoded)
    if stored > MAX_BYTES:
        _fail("protected archive stored payload bytes exceed their bound")
    index_identity = source["index_identity"]
    if index_identity[0] == os.fstat(_ACTIVITY.get()).st_dev:
        index_identity = (intent["lock_identity"]["device"], *index_identity[1:])
    return {"schema": CAPTURE_SCHEMA, "archive_id": intent["archive_id"], "run_binding": intent["run_binding"],
            "intent_sha256": _digest(intent), "manifest_sha256": hashlib.sha256(encoded).hexdigest(),
            "logical_sha256": _digest(manifest["entries"]), "objects_sha256": _digest(manifest["objects"]),
            "source_identity_sha256": _digest({"tree": tree_identity, "index": index_identity}),
            "counts": {**manifest["counts"], "stored_bytes": stored},
            "limits": {"combined_entries": MAX_ENTRIES, "logical_and_stored_bytes": MAX_BYTES,
                       "metadata_bytes": MAX_METADATA, "planned_recovery_copies": 2},
            "authority": "diagnostic-only"}


def _capture_new(worktree, *, run_root, archive_id, expected_head, expected_intent):
    """Capture private diagnostics only. The source is never modified or removed."""
    worktree, run_root = Path(worktree), Path(run_root)
    # Never put output beneath the candidate or capture the store recursively.
    store_path = run_root / STORE
    if worktree == store_path or worktree in store_path.parents or store_path in worktree.parents:
        _fail("protected archive source and run store must be disjoint")
    with _directory(worktree):
        pass
    namespace = (os.fstat(_ACTIVITY.get()).st_dev, expected_intent["lock_identity"]["device"])
    rows, tree_identity, tree_bytes = _walk(worktree, device_namespace=namespace)
    source = _source(worktree, expected_head)
    objects, _ = _objects(worktree, source)
    patch_hash = hashlib.sha256()
    patch_bytes = 0

    def measure_patch(chunk):
        nonlocal patch_bytes
        patch_hash.update(chunk)
        patch_bytes += len(chunk)

    _patch(worktree, source["head"], measure_patch)
    patch_info = {"sha256": patch_hash.hexdigest(), "bytes": patch_bytes}
    counts = _account(rows, objects, tree_bytes, len(source["index"]), patch_bytes)
    with _store(run_root, archive_id, create=True,
                binding_device=expected_intent["lock_identity"]["device"]) as (store_fd, run_binding):
        # Archive plus two retained independent recoveries, pack/index overhead
        # and filesystem blocks. This sampled check does not reserve disk space.
        estimate = counts["logical_bytes"] + len(_json(rows)) + len(_json(objects))
        _space(store_fd, 3 * (estimate + MAX_METADATA) + counts["combined_entries"] * 12288)
        archive_fd = os.open(archive_id, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=store_fd)
        try:
            with _file(archive_fd, "tree.bin", create=True) as (stream, _):
                if _walk(worktree, stream.write, device_namespace=namespace) != (rows, tree_identity, tree_bytes):
                    _fail("protected archive source drifted during capture")
            _write(archive_fd, "index.bin", source["index"])
            with _file(archive_fd, "staged.patch", create=True) as (stream, _):
                _patch(worktree, source["head"], stream.write)
            with _file(archive_fd, "history.pack", create=True) as (stream, _):
                _pack(worktree, source, stream.write)
            payloads = {name: _hash_file(archive_fd, name) for name in PAYLOADS}
            if payloads["staged.patch"] != patch_info:
                _fail("protected archive staged patch drifted during capture")
            counts = _account(rows, objects, tree_bytes, len(source["index"]), payloads["staged.patch"]["bytes"])
            manifest = {"schema": MANIFEST_SCHEMA, "run_binding": run_binding, "archive_id": archive_id,
                        "head": source["head"], "object_format": source["object_format"], "entries": rows,
                        "objects": objects, "staged_sha256": source["staged_sha256"],
                        "blob_ids": [oid.decode() for oid in sorted(source["blob_ids"])],
                        "tree_ids": [oid.decode() for oid in sorted(source["tree_ids"])],
                        "payloads": payloads, "counts": counts}
            encoded = _json(manifest)
            stored = sum(row["bytes"] for row in payloads.values()) + len(encoded)
            if stored > MAX_BYTES:
                _fail("protected archive stored payload bytes exceed their bound")
            _write(archive_fd, "manifest.json", encoded)
            if _read(archive_fd, "manifest.json") != encoded:
                _fail("protected archive manifest readback failed")
            if _source(worktree, expected_head) != source or _objects(worktree, source)[0] != objects:
                _fail("protected archive Git source drifted before publication")
            if _walk(worktree, device_namespace=namespace) != (rows, tree_identity, tree_bytes):
                _fail("protected archive source drifted before publication")
            if {name: _hash_file(archive_fd, name) for name in PAYLOADS} != payloads:
                _fail("protected archive payload drifted before publication")
            proof = _capture_record(expected_intent, manifest, encoded, source, tree_identity)
            _write(archive_fd, "capture.json", _json(proof))
            return proof
        finally:
            os.close(archive_fd)


def _derive_capture(fd, intent):
    """Recompute complete capture from current source, never trust terminal JSON."""
    _require_started(fd, intent)
    if not _exists(fd, "manifest.json"):
        if _exists(fd, "capture.json"):
            _fail("protected archive published capture lost its manifest")
        raise PartialAttempt("protected archive capture data is incomplete")
    encoded = _read(fd, "manifest.json")
    manifest = json.loads(encoded)
    repo = Path(intent["source"]["worktree"])
    head = intent["source"]["expected_head"]
    observed_tree = []
    namespace = (os.fstat(_ACTIVITY.get()).st_dev, intent["lock_identity"]["device"])

    def tree_bytes(sink):
        observed_tree.append(_walk(repo, sink, device_namespace=namespace))

    tree_info = _measure(tree_bytes)
    rows, tree_identity, size = observed_tree[0]
    source = _source(repo, head)
    objects, _ = _objects(repo, source)
    payloads = {"tree.bin": tree_info,
                "index.bin": {"sha256": hashlib.sha256(source["index"]).hexdigest(), "bytes": len(source["index"])},
                "staged.patch": _measure(lambda sink: _patch(repo, head, sink)),
                "history.pack": _measure(lambda sink: _pack(repo, source, sink))}
    derived = {"schema": MANIFEST_SCHEMA, "run_binding": intent["run_binding"], "archive_id": intent["archive_id"],
               "head": head, "object_format": source["object_format"], "entries": rows, "objects": objects,
               "staged_sha256": source["staged_sha256"],
               "blob_ids": [oid.decode() for oid in sorted(source["blob_ids"])],
               "tree_ids": [oid.decode() for oid in sorted(source["tree_ids"])], "payloads": payloads,
               "counts": _account(rows, objects, size, len(source["index"]), payloads["staged.patch"]["bytes"])}
    if (encoded != _json(derived) or manifest != derived
            or {name: _hash_file(fd, name) for name in PAYLOADS} != payloads):
        _fail("protected archive capture differs from independently observed source")
    if (_walk(repo, device_namespace=namespace) != observed_tree[0] or _source(repo, head) != source
            or _objects(repo, source)[0] != objects):
        _fail("protected archive source drifted during reconciliation")
    proof = _capture_record(intent, derived, encoded, source, tree_identity)
    if _exists(fd, "capture.json") and _read(fd, "capture.json") != _json(proof):
        _fail("protected archive capture terminal conflicts with derived bytes")
    _require_started(fd, intent)
    return proof


@_public
def capture(worktree, *, run_root, archive_id, expected_head, expected_intent):
    """Execute data once; completed interrupted publication can be reconciled."""
    if (expected_intent.get("kind") != "capture" or expected_intent.get("archive_id") != archive_id
            or expected_intent.get("source") != {"worktree": str(worktree), "expected_head": expected_head}):
        _fail("protected archive capture does not match prepared intent")
    with _attempt(run_root, expected_intent) as (fd, _):
        if _start(fd, expected_intent):
            return _capture_new(worktree, run_root=run_root, archive_id=archive_id,
                                expected_head=expected_head, expected_intent=expected_intent)
        proof = _derive_capture(fd, expected_intent)
        if not _exists(fd, "capture.json"):
            _write(fd, "capture.json", _json(proof))
        return proof


def _relative(value):
    raw = base64.b64decode(value, validate=True)
    parts = raw.split(b"/") if raw else []
    if any(part in {b"", b".", b"..", b".git"} or b"\0" in part for part in parts):
        _fail("protected archive manifest path is unsafe")
    return os.fsdecode(raw), [os.fsdecode(part) for part in parts]


def _restore_tree(archive_fd, checkout, rows):
    """Create only manifested paths; ancestor traversal uses pinned no-follow FDs."""
    seen = set()
    directories = []
    offset = 0
    with _directory(checkout, private=True) as root_fd:
        with _file(archive_fd, "tree.bin") as (data, _):
            for row in rows:
                relative, parts = _relative(row["path"])
                if relative in seen or type(row["mode"]) is not int or not 0 <= row["mode"] <= 0o7777:
                    _fail("protected archive tree manifest is malformed")
                seen.add(relative)
                if not parts:
                    if len(seen) != 1 or row["kind"] != "directory":
                        _fail("protected archive tree root is malformed")
                    directories.append((relative, row["mode"]))
                    continue
                fd = os.dup(root_fd)
                try:
                    for part in parts[:-1]:
                        child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                        os.close(fd)
                        fd = child
                    name = parts[-1]
                    if row["kind"] == "directory":
                        os.mkdir(name, 0o700, dir_fd=fd)
                        directories.append((relative, row["mode"]))
                    elif row["kind"] == "symlink":
                        target = os.fsdecode(base64.b64decode(row["target"], validate=True))
                        os.symlink(target, name, dir_fd=fd)
                        observed = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        if stat.S_IMODE(observed.st_mode) != row["mode"]:
                            os.chmod(name, row["mode"], dir_fd=fd, follow_symlinks=False)
                    elif row["kind"] == "file":
                        if row["offset"] != offset or type(row["size"]) is not int or row["size"] < 0:
                            _fail("protected archive tree offset is malformed")
                        remaining = row["size"]
                        content_hash = hashlib.sha256()
                        with _file(fd, name, create=True, private=False) as (out, _):
                            while remaining:
                                chunk = data.read(min(remaining, 65536))
                                if not chunk:
                                    _fail("protected archive tree payload is incomplete")
                                out.write(chunk)
                                content_hash.update(chunk)
                                remaining -= len(chunk)
                                offset += len(chunk)
                            os.fchmod(out.fileno(), row["mode"])
                        if content_hash.hexdigest() != row["sha256"]:
                            _fail("protected archive recovered content differs")
                    else:
                        _fail("protected archive tree kind is unsupported")
                finally:
                    os.close(fd)
            if data.read(1):
                _fail("protected archive tree payload has trailing bytes")
        for relative, mode in reversed(directories):
            with _directory(checkout / relative) as fd:
                os.fchmod(fd, mode)


def _verified_capture(archive_fd, run_binding, archive_id, expected_proof):
    proof = json.loads(_read(archive_fd, "capture.json"))
    if (proof != expected_proof or proof.get("schema") != CAPTURE_SCHEMA
            or proof.get("archive_id") != archive_id or proof.get("run_binding") != run_binding
            or proof.get("authority") != "diagnostic-only"):
        _fail("protected archive independently held proof does not match")
    intent = json.loads(_read(archive_fd, "intent.json"))
    if (intent.get("kind") != "capture" or intent.get("archive_id") != archive_id
            or _digest(intent) != proof.get("intent_sha256")):
        _fail("protected archive capture intent binding differs")
    _require_started(archive_fd, intent)
    encoded = _read(archive_fd, "manifest.json")
    if hashlib.sha256(encoded).hexdigest() != proof["manifest_sha256"]:
        _fail("protected archive manifest integrity failed")
    manifest = json.loads(encoded)
    if (manifest["schema"] != MANIFEST_SCHEMA or manifest["run_binding"] != run_binding
            or manifest["archive_id"] != archive_id or set(manifest["payloads"]) != set(PAYLOADS)
            or _digest(manifest["entries"]) != proof["logical_sha256"]
            or _digest(manifest["objects"]) != proof["objects_sha256"]):
        _fail("protected archive manifest binding failed")
    if {name: _hash_file(archive_fd, name) for name in PAYLOADS} != manifest["payloads"]:
        _fail("protected archive payload integrity failed")
    stored = sum(row["bytes"] for row in manifest["payloads"].values()) + len(encoded)
    if stored > MAX_BYTES or stored != proof["counts"]["stored_bytes"]:
        _fail("protected archive stored byte binding failed")
    counts = _account(manifest["entries"], manifest["objects"], manifest["payloads"]["tree.bin"]["bytes"],
                      manifest["payloads"]["index.bin"]["bytes"], manifest["payloads"]["staged.patch"]["bytes"])
    if counts != manifest["counts"] or counts != {k: proof["counts"][k] for k in counts}:
        _fail("protected archive count binding failed")
    _require_started(archive_fd, intent)
    return proof, manifest


def _verify_checkout(target, target_fd, manifest, expected_git_metadata=None):
    """Read-only logical verification, shared by first recovery and later readers."""
    checkout = target / "checkout"
    git_dir = checkout / ".git"
    with _directory(git_dir, private=True):
        pass
    git_before = _walk(git_dir)
    metadata_sha256 = _digest(git_before[0])
    if expected_git_metadata is not None and metadata_sha256 != expected_git_metadata:
        _fail("protected archive quarantine Git metadata changed")
    if (any(row["kind"] == "symlink" for row in git_before[0])
            or any(os.path.lexists(git_dir / name) for name in
                   ("commondir", "objects/info/alternates", "shallow", "config.worktree", "info/grafts"))):
        _fail("protected archive recovery has an external object dependency")
    with _directory(git_dir, private=True) as git_fd:
        if _read(git_fd, "HEAD") != manifest["head"].encode() + b"\n":
            _fail("protected archive quarantine HEAD differs")
        if _read(git_fd, "config") != _recovery_config(manifest["object_format"]):
            _fail("protected archive quarantine configuration differs")
    tree_before = _walk(checkout)
    recovered = _source(checkout, manifest["head"])
    object_rows, _ = _objects(checkout, recovered)
    if (object_rows != manifest["objects"] or recovered["staged_sha256"] != manifest["staged_sha256"]
            or {"sha256": hashlib.sha256(recovered["index"]).hexdigest(),
                "bytes": len(recovered["index"])} != manifest["payloads"]["index.bin"]
            or sorted(oid.decode() for oid in recovered["tree_ids"]) != manifest["tree_ids"]
            or sorted(oid.decode() for oid in recovered["blob_ids"]) != manifest["blob_ids"]
            or tree_before[0] != manifest["entries"]):
        _fail("protected archive logical recovery differs")
    if _hash_file(target_fd, "staged.patch") != manifest["payloads"]["staged.patch"]:
        _fail("protected archive staged patch recovery differs")
    all_objects = _git(checkout, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()
    if sorted(all_objects) != recovered["oids"]:
        _fail("protected archive recovered object closure differs")
    _git(checkout, "fsck", "--full", "--no-reflogs", "--no-dangling", manifest["head"])
    # Includes raw index bytes, inode/mode/mtime/ctime. GIT_OPTIONAL_LOCKS=0
    # disables optional index refresh; any unexpected write still fails closed.
    if _walk(checkout) != tree_before or _walk(git_dir) != git_before:
        _fail("protected archive read-only verification observed changed content")
    return metadata_sha256


def _recovery_config(algorithm):
    if algorithm not in {"sha1", "sha256"}:
        _fail("protected archive object format is unsupported")
    version = "1" if algorithm == "sha256" else "0"
    value = "[core]\nrepositoryformatversion = " + version + "\nbare = false\nfilemode = true\nlogallrefupdates = false\n"
    if algorithm == "sha256":
        value += "[extensions]\nobjectformat = sha256\n"
    return value.encode()


def _owned_git_metadata(fd, name, data):
    with _file(fd, name) as (_, st):
        pass
    descriptor = os.open(name, os.O_WRONLY | os.O_NOFOLLOW, dir_fd=fd)
    try:
        if _identity(os.fstat(descriptor)) != _identity(st):
            _fail("protected archive fresh Git metadata changed")
        os.ftruncate(descriptor, 0)
        with os.fdopen(descriptor, "wb", closefd=False) as output:
            output.write(data)
            output.flush()
            os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _recovery_record(intent, manifest, git_metadata):
    proof = intent["capture_proof"]
    return {"schema": RECOVERY_SCHEMA, "archive_id": intent["archive_id"], "run_binding": intent["run_binding"],
            "capture_sha256": _digest(proof), "logical_sha256": proof["logical_sha256"],
            "objects_sha256": proof["objects_sha256"], "recovery_id": intent["recovery_id"],
            "intent_sha256": _digest(intent), "git_metadata_sha256": git_metadata,
            "index_sha256": manifest["payloads"]["index.bin"]["sha256"],
            "staged_patch_sha256": manifest["payloads"]["staged.patch"]["sha256"],
            "independent_git": True, "recovered_code_executed": False, "authority": "diagnostic-only"}


def _materialized(intent):
    return {"schema": "workflow/protected-archive-materialized-v1", "intent_sha256": _digest(intent)}


def _bound_intent(path, proof):
    with _directory(path, private=True) as fd:
        intent = json.loads(_read(fd, "intent.json"))
    if _digest(intent) != proof.get("intent_sha256"):
        _fail("protected archive independently held intent binding differs")
    return intent


@_public
def verify_capture(*, run_root, archive_id, expected_proof):
    """Read only; missing complete artifacts never degrade to a partial attempt."""
    run_root = Path(run_root)
    if not isinstance(archive_id, str) or HEX.fullmatch(archive_id) is None:
        _fail("protected archive identifier is invalid")
    intent = _bound_intent(run_root / STORE / archive_id, expected_proof)
    with _attempt(run_root, intent) as (fd, _):
        proof, _ = _verified_capture(fd, intent["run_binding"], archive_id, expected_proof)
        return proof


def _derive_recovery(run_root, fd, target, intent):
    _require_started(fd, intent)
    if not _exists(fd, "materialized.json"):
        if _exists(fd, "recovery.json"):
            _fail("protected archive published recovery lost its materialization record")
        raise PartialAttempt("protected archive recovery data is incomplete")
    if _read(fd, "materialized.json") != _json(_materialized(intent)):
        _fail("protected archive materialization binding differs")
    proof = intent["capture_proof"]
    verify_capture(run_root=run_root, archive_id=intent["archive_id"], expected_proof=proof)
    with _directory(Path(run_root) / STORE / intent["archive_id"], private=True) as archive_fd:
        _, manifest = _verified_capture(archive_fd, proof["run_binding"], intent["archive_id"], proof)
        git_metadata = _verify_checkout(target, fd, manifest)
        _verified_capture(archive_fd, proof["run_binding"], intent["archive_id"], proof)
    result = _recovery_record(intent, manifest, git_metadata)
    if _exists(fd, "recovery.json") and _read(fd, "recovery.json") != _json(result):
        _fail("protected archive recovery terminal conflicts with derived bytes")
    _require_started(fd, intent)
    return result


@_public
def verify_recovery(*, run_root, archive_id, recovery_id, expected_capture_proof, expected_recovery_proof):
    """Strict read-only verification of a previously owner-journaled complete proof."""
    run_root = Path(run_root)
    if (not isinstance(archive_id, str) or HEX.fullmatch(archive_id) is None
            or not isinstance(recovery_id, str) or HEX.fullmatch(recovery_id) is None):
        _fail("protected archive recovery identifier is invalid")
    target = run_root / STORE / "quarantines" / recovery_id
    intent = _bound_intent(target, expected_recovery_proof)
    if (intent.get("kind") != "recovery" or intent.get("archive_id") != archive_id
            or intent.get("recovery_id") != recovery_id or intent.get("capture_proof") != expected_capture_proof):
        _fail("protected archive recovery intent differs from trusted proof")
    with _attempt(run_root, intent) as (fd, target):
        if _read(fd, "recovery.json") != _json(expected_recovery_proof):
            _fail("protected archive independently held recovery proof does not match")
        result = _derive_recovery(run_root, fd, target, intent)
        if result != expected_recovery_proof:
            _fail("protected archive independently held recovery proof differs")
        return result


def _recover_new(*, run_root, archive_id, recovery_id, expected_proof, expected_intent):
    """Independently restore in a new same-run quarantine; grant no other effects."""
    run_root = Path(run_root)
    if not isinstance(recovery_id, str) or HEX.fullmatch(recovery_id) is None:
        _fail("protected archive recovery identifier is invalid")
    verify_capture(run_root=run_root, archive_id=archive_id, expected_proof=expected_proof)
    with _store(run_root, archive_id) as (store_fd, _):
        run_binding = expected_proof["run_binding"]
        archive_path = run_root / STORE / archive_id
        with _directory(archive_path, private=True) as archive_fd:
            proof, manifest = _verified_capture(archive_fd, run_binding, archive_id, expected_proof)
            counts = manifest["counts"]
            _space(store_fd, proof["counts"]["stored_bytes"] + MAX_METADATA
                   + counts["combined_entries"] * 4096)
            target = run_root / STORE / "quarantines" / recovery_id
            with _directory(target, private=True) as opened:
                target_fd = os.dup(opened)
            try:
                intent = expected_intent
                checkout_fd = _mkdir(target_fd, "checkout")
                os.close(checkout_fd)
                checkout = target / "checkout"
                if manifest["object_format"] not in {"sha1", "sha256"}:
                    _fail("protected archive object format is unsupported")
                _git(checkout, "init", "--quiet", "--template=", "--object-format=" + manifest["object_format"], ".")
                with _file(archive_fd, "history.pack") as (pack, _):
                    _git(checkout, "index-pack", "--stdin", "--strict", "--threads=1",
                         "--max-input-size=" + str(MAX_BYTES), input_file=pack)
                with _directory(checkout / ".git", private=True) as git_fd:
                    _write(git_fd, "index", _read(archive_fd, "index.bin"))
                    _owned_git_metadata(git_fd, "HEAD", manifest["head"].encode() + b"\n")
                    _owned_git_metadata(git_fd, "config", _recovery_config(manifest["object_format"]))
                _restore_tree(archive_fd, checkout, manifest["entries"])
                # Preserve the exact captured patch. Re-rendering it would depend
                # on source-local diff settings/info attributes not in the tree.
                with _file(archive_fd, "staged.patch") as (original_patch, _):
                    with _file(target_fd, "staged.patch", create=True) as (restored_patch, _):
                        while chunk := original_patch.read(65536):
                            restored_patch.write(chunk)
                _write(target_fd, "materialized.json", _json(_materialized(intent)))
                git_metadata_sha256 = _verify_checkout(target, target_fd, manifest)
                _verified_capture(archive_fd, run_binding, archive_id, expected_proof)
                if _read(target_fd, "intent.json") != _json(intent):
                    _fail("protected archive intent changed during recovery")
                result = _recovery_record(intent, manifest, git_metadata_sha256)
                _write(target_fd, "recovery.json", _json(result))
                return result
            finally:
                os.close(target_fd)


@_public
def recover(*, run_root, archive_id, recovery_id, expected_proof, expected_intent):
    """Restore once; canonical resume publishes only a missing complete terminal."""
    if (expected_intent.get("kind") != "recovery" or expected_intent.get("archive_id") != archive_id
            or expected_intent.get("recovery_id") != recovery_id
            or expected_intent.get("capture_proof") != expected_proof):
        _fail("protected archive recovery does not match prepared intent")
    with _attempt(run_root, expected_intent) as (fd, target):
        if _start(fd, expected_intent):
            return _recover_new(run_root=Path(run_root), archive_id=archive_id, recovery_id=recovery_id,
                                expected_proof=expected_proof, expected_intent=expected_intent)
        result = _derive_recovery(run_root, fd, target, expected_intent)
        if not _exists(fd, "recovery.json"):
            _write(fd, "recovery.json", _json(result))
        return result


def _retained(target, *, _content=True):
    """Opaque bounded physical accounting/fingerprint, including partial metadata."""
    records = []
    stored = allocated = 0
    deadline = time.monotonic() + MAX_SECONDS

    def visit(parent, name, relative):
        nonlocal stored, allocated
        if len(records) >= MAX_ENTRIES + 128 or time.monotonic() > deadline:
            _fail("protected archive retained observation exceeds its bound")
        st = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if st.st_uid != os.getuid():
            _fail("protected archive retained ownership differs")
        row = {"path": os.fsencode(relative).hex(), "identity": _identity(st)}
        records.append(row)
        stored += st.st_size
        allocated += getattr(st, "st_blocks", (st.st_size + 511) // 512) * 512
        if max(stored, allocated) > MAX_BYTES + 4 * MAX_METADATA:
            _fail("protected archive retained bytes exceed their bound")
        if stat.S_ISDIR(st.st_mode):
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                if _identity(os.fstat(child)) != _identity(st):
                    _fail("protected archive retained directory changed")
                names = []
                with os.scandir(child) as children:
                    for item in children:
                        names.append(item.name)
                        if len(names) + len(records) > MAX_ENTRIES + 128:
                            _fail("protected archive retained entries exceed their bound")
                for item in sorted(names, key=os.fsencode):
                    visit(child, item, relative + "/" + item)
                if _identity(os.fstat(child)) != _identity(st):
                    _fail("protected archive retained directory changed")
            finally:
                os.close(child)
        elif stat.S_ISREG(st.st_mode):
            value = hashlib.sha256()
            with _file(parent, name, private=False) as (data, opened):
                if _identity(opened) != _identity(st):
                    _fail("protected archive retained entry changed")
                if _content:
                    while chunk := data.read(65536):
                        value.update(chunk)
                if _identity(os.fstat(data.fileno())) != _identity(st):
                    _fail("protected archive retained entry changed")
            if _content:
                row["sha256"] = value.hexdigest()
        elif stat.S_ISLNK(st.st_mode) and st.st_nlink == 1:
            row["target_sha256"] = hashlib.sha256(os.fsencode(os.readlink(name, dir_fd=parent))).hexdigest()
        else:
            _fail("protected archive retained entry is unsafe")
        if _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != _identity(st):
            _fail("protected archive retained entry changed")

    with _directory(target, private=True) as fd:
        visit(fd, ".", "")
    return {"entries": len(records), "stored_bytes": stored, "allocated_bytes": allocated}, _digest(records)


@_public
def _inventory_binding(*, run_root, expected_intent):
    """Complete ephemeral attempt identities under existing exclusive custody.

    Includes recovery descendants and their private Git database. This is only
    a freshness observation around the unchanged full codec verifier, never an
    independently admissible proof or a persistent cache.
    """
    with _attempt(run_root, expected_intent) as (_, target):
        return _retained(target, _content=False)


@_public
def _inventory_orphan_binding(*, run_root, kind, archive_id, recovery_id=None):
    """Observe an owner-authenticated pre-intent orphan without adopting it.

    The retirement owner alone proves serialized Python preparation stopped.
    This read creates no intent/lock and establishes no data or effect authority.
    """
    if (kind not in {"capture", "recovery"} or not isinstance(archive_id, str)
            or HEX.fullmatch(archive_id) is None
            or (kind == "capture" and recovery_id is not None)
            or (kind == "recovery" and (not isinstance(recovery_id, str)
                or HEX.fullmatch(recovery_id) is None))):
        _fail("protected archive orphan identity is malformed")
    run_root = Path(run_root)
    with _store(run_root, archive_id):
        target = (run_root / STORE / archive_id if kind == "capture"
                  else run_root / STORE / "quarantines" / recovery_id)
        return _retained(target, _content=False)


@_public
def observe_attempt(*, run_root, expected_intent):
    """No writes: exact locked attempt, opaque retention and independent completeness.

    A caller with an already journaled complete proof MUST use verify_* first;
    observing an intent alone cannot erase previously known completion/corruption.
    """
    with _attempt(run_root, expected_intent) as (fd, target):
        before = _retained(target)
        if not _exists(fd, "started.json"):
            if set(os.listdir(fd)) != {"activity.lock", "intent.json"}:
                _fail("protected archive unstarted attempt has conflicting artifacts")
            state, proof = "prepared", None
        else:
            _require_started(fd, expected_intent)
            try:
                proof = (_derive_capture(fd, expected_intent) if expected_intent["kind"] == "capture"
                         else _derive_recovery(run_root, fd, target, expected_intent))
                state = "complete"
            except PartialAttempt:
                state, proof = "partial", None
        if _retained(target) != before:
            _fail("protected archive attempt changed during read-only observation")
        return {"schema": OBSERVATION_SCHEMA, "intent_sha256": _digest(expected_intent),
                "state": state, "proof": proof, "retained_counts": before[0],
                "retained_sha256": before[1], "quiescence": {
                    "lock_identity": expected_intent["lock_identity"], "exclusive_observed": True}}
