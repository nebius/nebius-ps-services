"""Digest-only preservation of exact stopped candidates that cannot be copied.

No deletion, extraction, capacity release or implementation admission occurs here.
The original checkout and common Git object database remain recovery dependencies.
"""

import hashlib
import os
from pathlib import Path
import stat
import time

import workflow_execution as engine
from workflow_state import digest, read, write

MAX_ENTRIES = 100_000
MAX_BYTES = 4 * 1024**3
MAX_SECONDS = 120
MAX_INDEX = 16 * 1024**2
REASONS = {"sensitive_content", "archive_bytes", "archive_entries", "archive_git_bytes", "archive_storage"}
SCHEMA = "workflow/revision-candidate-retained-v1"
CURRENT_SCHEMA = "workflow/current-contract-candidate-retained-v1"
CURRENT_REASON = "current_contract_history"


def _reasons(schema):
    if schema == SCHEMA:
        return REASONS
    if schema == CURRENT_SCHEMA:
        return {CURRENT_REASON}
    _fail("protected retention schema is unsupported")


def _fail(message):
    raise engine.ExecutionError("RETIREMENT_REQUIRED", message)


def _identity(value):
    return (value.st_dev, value.st_ino, value.st_mode, value.st_uid, value.st_nlink,
            value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def _index_content(worktree, ordered, limit, deadline):
    """Verify actual blob bytes in one bounded stream, including resolve-undo."""
    from workflow_revision_retirement import _git_bytes
    position = size_left = count = 0
    header = bytearray()
    object_hash = content_hash = None
    newline = False
    result = hashlib.sha256()

    def consume(chunk):
        nonlocal position, size_left, object_hash, content_hash, newline, count
        count += len(chunk)
        offset = 0
        while offset < len(chunk):
            if time.monotonic() > deadline:
                _fail("protected object fingerprint timed out")
            if newline:
                if chunk[offset] != 10:
                    _fail("protected index object stream is malformed")
                offset += 1
                position += 1
                newline = False
                object_hash = content_hash = None
            elif object_hash is None:
                if position >= len(ordered):
                    _fail("protected index object stream has trailing data")
                end = chunk.find(b"\n", offset)
                stop = end if end >= 0 else len(chunk)
                header.extend(chunk[offset:stop])
                if len(header) > 128:
                    _fail("protected index object header exceeds its bound")
                offset = stop
                if end < 0:
                    continue
                offset += 1
                fields = bytes(header).split()
                header.clear()
                if (len(fields) != 3 or fields[:2] != [ordered[position].encode(), b"blob"]
                        or not fields[2].isdigit() or int(fields[2]) > limit):
                    _fail("protected index object is unavailable or oversized")
                size_left = int(fields[2])
                algorithm = "sha1" if len(ordered[position]) == 40 else "sha256"
                object_hash = hashlib.new(algorithm, b"blob " + str(size_left).encode() + b"\0")
                content_hash = hashlib.sha256()
            else:
                size = min(size_left, len(chunk) - offset)
                content = memoryview(chunk)[offset:offset + size]
                object_hash.update(content)
                content_hash.update(content)
                size_left -= size
                offset += size
            if object_hash is not None and size_left == 0 and not newline:
                if object_hash.hexdigest() != ordered[position]:
                    _fail("protected index object content changed")
                result.update(digest({"oid": ordered[position], "content_sha256": content_hash.hexdigest()}).encode())
                newline = True

    _git_bytes(worktree, "cat-file", "--batch",
               input_data="".join(oid + "\n" for oid in ordered).encode(), limit=limit,
               on_stdout=consume, timeout=max(.001, deadline - time.monotonic()))
    if position != len(ordered) or header or object_hash is not None or newline:
        _fail("protected index object stream is incomplete")
    return result.hexdigest(), count


def fingerprint(worktree):
    """Read each byte in bounded chunks; persist only digests and aggregate counts."""
    return _fingerprint(worktree, content=True)


def _inventory_binding(worktree):
    """Ephemeral read-set identity, never a content or retention verdict.

    The excluded caller brackets a full fingerprint with these observations.
    Shared Git object storage has no local metadata closure, so its exact blob
    bytes remain verified on every observation, including final publication.
    """
    return _fingerprint(worktree, content=False)


def _fingerprint(worktree, *, content):
    from workflow_revision_retirement import _git_bytes, ArchiveIneligible
    deadline = time.monotonic() + MAX_SECONDS
    count = total = 0
    discovered = 1
    registration = engine.worktrees(worktree).get(worktree.resolve(), {})
    if "locked" not in registration:
        _fail("protected candidate must keep its owner worktree lock")
    lock_sha256 = digest(registration["locked"])

    def check():
        if time.monotonic() > deadline:
            _fail("protected retention fingerprint timed out")

    def regular(path, limit):
        nonlocal total
        engine._reject_symlink_components(path, "protected candidate")
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(descriptor)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or before.st_uid != os.getuid() or before.st_size > limit):
                _fail("protected retention requires bounded owned single-link regular files")
            result = hashlib.sha256()
            consumed = 0
            if content:
                while chunk := os.read(descriptor, 65536):
                    check()
                    consumed += len(chunk)
                    total += len(chunk)
                    if consumed > limit or total > MAX_BYTES:
                        _fail("protected retention fingerprint exceeds its byte bound")
                    result.update(chunk)
            else:
                check()
                consumed = before.st_size
                total += consumed
                if total > MAX_BYTES:
                    _fail("protected retention fingerprint exceeds its byte bound")
            if (consumed != before.st_size or _identity(before) != _identity(os.fstat(descriptor))
                    or _identity(before) != _identity(path.lstat())):
                _fail("protected candidate changed during observation")
            return {"identity": _identity(before), **({"sha256": result.hexdigest()} if content else {})}
        finally:
            os.close(descriptor)

    def visit(path):
        nonlocal count, discovered
        check()
        before = path.lstat()
        if before.st_uid != os.getuid():
            _fail("protected candidate ownership changed")
        count += 1
        if count > MAX_ENTRIES:
            _fail("protected retention fingerprint exceeds its entry bound")
        if stat.S_ISREG(before.st_mode):
            result = regular(path, MAX_BYTES - total)
        elif stat.S_ISLNK(before.st_mode):
            result = {"identity": _identity(before), "target_sha256":
                      hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()}
        elif stat.S_ISDIR(before.st_mode):
            engine._reject_symlink_components(path, "protected candidate directory")
            children = []
            with os.scandir(path) as entries:
                for entry in entries:
                    check()
                    if entry.name == ".git":
                        if path == worktree:
                            continue
                        _fail("nested Git prevents protected retention")
                    children.append(entry.name)
                    discovered += 1
                    if discovered > MAX_ENTRIES:
                        _fail("protected retention fingerprint exceeds its entry bound")
            tree = hashlib.sha256()
            for name in sorted(children):
                # Names and symlink targets may contain sensitive text; hash locally.
                tree.update(digest({"name": name, "entry": visit(path / name)}).encode())
            result = {"identity": _identity(before), "children_sha256": tree.hexdigest()}
        else:
            _fail("special file prevents protected retention")
        if _identity(before) != _identity(path.lstat()):
            _fail("protected candidate changed during observation")
        return digest(result)

    tree = visit(worktree)
    try:
        if _git_bytes(worktree, "rev-parse", "--shared-index-path", limit=MAX_INDEX).strip():
            _fail("split index requires its existing owner; candidate remains retained")
        if _git_bytes(worktree, "ls-files", "--unmerged", limit=MAX_INDEX):
            _fail("unmerged index prevents protected retention")
        index = Path(engine.git(worktree, ["rev-parse", "--git-path", "index"], "locate protected index"))
        if not index.is_absolute():
            index = worktree / index
        before_index = regular(index, MAX_INDEX)
        rows = _git_bytes(worktree, "ls-files", "--stage", "--resolve-undo", "-z", limit=MAX_INDEX).split(b"\0")
        if len(rows) > MAX_ENTRIES * 4 + 1:
            _fail("protected index exceeds its entry bound")
        identities = set()
        for row in filter(None, rows):
            fields = row.split(b"\t", 1)[0].split()
            if (len(fields) != 3 or fields[0] not in {b"100644", b"100755", b"120000"}
                    or fields[2] not in {b"0", b"1", b"2", b"3"}):
                _fail("unsupported index prevents protected retention")
            oid = fields[1].decode("ascii")
            if engine.SHA_RE.fullmatch(oid) is None:
                _fail("protected index object identity is invalid")
            identities.add(oid)
        ordered = sorted(identities)
        objects_sha256, object_bytes = _index_content(worktree, ordered, MAX_BYTES - total, deadline)
        total += object_bytes
        if regular(index, MAX_INDEX) != before_index:
            _fail("protected index changed during observation")
    except ArchiveIneligible as error:
        raise engine.ExecutionError("RETIREMENT_REQUIRED", "protected index observation exceeds its bound") from error
    check()
    current_registration = engine.worktrees(worktree).get(worktree.resolve(), {})
    if "locked" not in current_registration or digest(current_registration["locked"]) != lock_sha256:
        _fail("protected candidate worktree lock changed during observation")
    return {"tree_sha256": tree, "index_sha256": digest(before_index),
            "index_objects_sha256": objects_sha256, "worktree_lock_sha256": lock_sha256,
            "entries": count, "observed_bytes": total, "index_objects": len(ordered)}


def verify(path, binding, repo, *, schema=SCHEMA):
    from workflow_revision_retirement import _identity as verify_identity
    value = read(path)
    if (set(value) != {"schema", "binding", "reason", "fingerprint", "disposition"}
            or value["schema"] != schema or value["binding"] != binding
            or value["reason"] not in _reasons(schema) or value["disposition"] != "protected-retained"):
        _fail("protected retention evidence changed")
    worktree = Path(binding["worktree"])
    verify_identity(repo, worktree, binding["branch"], binding["head"])
    if fingerprint(worktree) != value["fingerprint"]:
        _fail("protected candidate fingerprint changed")
    verify_identity(repo, worktree, binding["branch"], binding["head"])
    return value


def retain(path, binding, repo, reason, *, schema=SCHEMA):
    from workflow_revision_retirement import _identity as verify_identity
    if reason not in _reasons(schema) or any((path.parent / name).exists()
                                    for name in ("snapshot.json", "archived.json", "retired.json")):
        _fail("protected retention cannot replace archive evidence")
    worktree = Path(binding["worktree"])
    verify_identity(repo, worktree, binding["branch"], binding["head"])
    observed = fingerprint(worktree)
    verify_identity(repo, worktree, binding["branch"], binding["head"])
    if fingerprint(worktree) != observed:
        _fail("protected candidate drifted before publication")
    verify_identity(repo, worktree, binding["branch"], binding["head"])
    write(path, {"schema": schema, "binding": binding, "reason": reason,
                 "fingerprint": observed, "disposition": "protected-retained"}, exclusive=True)
