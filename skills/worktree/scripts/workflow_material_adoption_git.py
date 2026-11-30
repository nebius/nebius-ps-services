"""Exact dirty-authoring preservation for the narrow material-input owner.

Only SHA-1 index versions 2/3 with ordinary entries and optional TREE cache are
supported. Staged, sparse/split, hidden-flag or unreviewed states fail closed.
Git commands are supplied by the admitted operation's durable child owner.
"""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import stat
import struct

from workflow_material_adoption import require

OID = re.compile(r"[0-9a-f]{40}\Z")
FILE_LIMIT = 8 * 1024 * 1024
INDEX_LIMIT = 32 * 1024 * 1024
AUTHORED_COUNT = 59


def relative(name):
    require(type(name) is str and name and "\0" not in name and "\n" not in name
            and "\r" not in name and not name.startswith("-")
            and PurePosixPath(name).as_posix() == name
            and not PurePosixPath(name).is_absolute()
            and not any(part in {"..", ".", ".git"} for part in PurePosixPath(name).parts),
            "unsafe authored path")
    return name


def _read_regular(path, *, root, limit):
    require(root == root.resolve() and path.is_relative_to(root), "file escapes reviewed checkout")
    current = root
    for part in path.relative_to(root).parts[:-1]:
        current /= part
        require(current.is_dir() and not current.is_symlink(), "unsafe authored ancestor")
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_uid == os.getuid()
            and not before.st_mode & 0o022 and before.st_size <= limit, "unsafe or oversized regular file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        opened = os.fstat(fd)
        require((before.st_dev, before.st_ino) == (opened.st_dev, opened.st_ino), "file changed on open")
        chunks, size = [], 0
        while chunk := os.read(fd, 65536):
            size += len(chunk)
            require(size <= limit, "regular file exceeds bound")
            chunks.append(chunk)
        after = os.fstat(fd)
        require((opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns)
                == (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "file changed while reading")
        return b"".join(chunks), stat.S_IMODE(opened.st_mode)
    finally:
        os.close(fd)


def parse_index(raw):
    """Decode real index entries, including flags which cached diff can hide."""
    require(32 <= len(raw) <= INDEX_LIMIT and raw[:4] == b"DIRC"
            and hashlib.sha1(raw[:-20]).digest() == raw[-20:], "invalid index checksum/header")
    version, count = struct.unpack_from("!II", raw, 4)
    require(version in {2, 3} and count <= 200000, "unsupported index format or count")
    entries, offset = {}, 12
    for _ in range(count):
        start = offset
        require(offset + 62 < len(raw) - 20, "truncated index entry")
        mode = struct.unpack_from("!I", raw, offset + 24)[0]
        oid = raw[offset + 40:offset + 60].hex()
        flags = struct.unpack_from("!H", raw, offset + 60)[0]
        require(not flags & 0xF000 and mode in {0o100644, 0o100755},
                "index has staged/conflict/extended/hidden flags or unsupported mode")
        end = raw.find(b"\0", offset + 62, len(raw) - 20)
        require(end >= 0, "index name is unterminated")
        try:
            name = relative(raw[offset + 62:end].decode("utf-8"))
        except UnicodeError as error:
            raise ValueError("unsupported index path encoding") from error
        require(name not in entries and (flags & 0xFFF) == min(len(raw[offset + 62:end]), 0xFFF),
                "duplicate or malformed index name")
        offset = start + ((end + 1 - start + 7) // 8) * 8
        require(offset <= len(raw) - 20 and not any(raw[end:offset]), "invalid index padding")
        entries[name] = {"mode": mode, "oid": oid, "stage": 0, "flags": 0}
    extensions = []
    while offset < len(raw) - 20:
        require(offset + 8 <= len(raw) - 20, "truncated index extension")
        signature, size = struct.unpack_from("!4sI", raw, offset)
        require(signature == b"TREE" and signature not in extensions
                and offset + 8 + size <= len(raw) - 20, "unsupported index extension")
        extensions.append(signature)
        offset += 8 + size
    require(offset == len(raw) - 20, "index trailing data is invalid")
    return entries


def _tree(raw):
    result = {}
    for entry in filter(None, raw.split(b"\0")):
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        name = relative(name.decode("utf-8"))
        require(kind == "blob" and mode in {"100644", "100755"} and OID.fullmatch(oid)
                and name not in result, "unsupported or duplicate tree entry")
        result[name] = {"mode": int(mode, 8), "oid": oid, "stage": 0, "flags": 0}
    return result


def _names(raw):
    names = [relative(name.decode("utf-8")) for name in raw.split(b"\0") if name]
    require(len(names) == len(set(names)), "duplicate Git path inventory")
    return set(names)


def _overlap(left, right):
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


def _allowed(name, claims):
    return any(name == c["path"] if c["kind"] == "exact" else
               name.startswith(c["path"] + "/") for c in claims)


def snapshot(checkout, reviewed_paths, claims, command, *, required_count=AUTHORED_COUNT):
    """Observe using a bounded owned Git reader with GIT_OPTIONAL_LOCKS=0."""
    require(checkout == checkout.resolve() and checkout.is_dir(), "unsafe candidate checkout")
    require(type(reviewed_paths) is list and 0 < len(reviewed_paths) <= 256
            and len(set(reviewed_paths)) == len(reviewed_paths)
            and (required_count is None or len(reviewed_paths) == required_count),
            "review must name the complete unique authored path set")
    for name in reviewed_paths:
        relative(name)
    require(type(claims) is list and claims and len(claims) <= 128, "initial TDD claims are missing")
    for claim in claims:
        require(type(claim) is dict and set(claim) == {"kind", "path"}
                and claim["kind"] in {"exact", "prefix"}, "initial TDD claim shape is invalid")
        relative(claim["path"])
    require(all(_allowed(name, claims) for name in reviewed_paths), "authoring escapes frozen initial TDD claims")
    head = command(["rev-parse", "HEAD"]).decode().strip()
    require(OID.fullmatch(head), "unsupported Git object format")
    index_path = Path(command(["rev-parse", "--path-format=absolute", "--git-path", "index"]).decode().strip())
    git_dir = Path(command(["rev-parse", "--absolute-git-dir"]).decode().strip())
    require(index_path == git_dir / "index" and git_dir == git_dir.resolve(), "foreign index path")
    raw, mode = _read_regular(index_path, root=git_dir, limit=INDEX_LIMIT)
    entries = parse_index(raw)
    require(entries == _tree(command(["ls-tree", "-rz", "HEAD"])), "candidate has staged authoring or index drift")
    changed = _names(command(["diff", "--name-only", "--no-renames", "-z", "HEAD"]))
    untracked = _names(command(["ls-files", "--others", "--exclude-standard", "-z"]))
    require(changed | untracked == set(reviewed_paths) and not changed & untracked,
            "actual authoring membership differs from the exact review")
    scopes = [":(literal)" + claim["path"] for claim in claims]
    require(not command(["ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *scopes]),
            "ignored files exist inside authoring claims")
    files = {}
    total = 0
    for name in sorted(reviewed_paths):
        data, file_mode = _read_regular(checkout / name, root=checkout, limit=FILE_LIMIT)
        total += len(data)
        require(total <= 64 * 1024 * 1024, "authoring inventory exceeds total byte bound")
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                       "mode": file_mode, "index_entry": entries.get(name),
                       "classification": "untracked" if name in untracked else "unstaged"}
    reread, reread_mode = _read_regular(index_path, root=git_dir, limit=INDEX_LIMIT)
    require((raw, mode) == (reread, reread_mode), "index changed during authoring observation")
    return {"head": head, "index_sha256": hashlib.sha256(raw).hexdigest(), "index_mode": mode,
            "index_entries": entries, "files": files}


def prepare_merge(checkout, incoming, reviewed_paths, claims, command):
    require(OID.fullmatch(incoming), "incoming aggregate commit is invalid")
    before = snapshot(checkout, reviewed_paths, claims, command)
    lines = command(["merge-tree", "--write-tree", before["head"], incoming]).decode().splitlines()
    require(len(lines) == 1 and OID.fullmatch(lines[0]), "canonical merge is not conflict-free")
    tree = lines[0]
    expected_entries = _tree(command(["ls-tree", "-rz", tree]))
    incoming_paths = {name for name in set(before["index_entries"]) | set(expected_entries)
                      if before["index_entries"].get(name) != expected_entries.get(name)}
    require(not any(_overlap(authored, changed) for authored in reviewed_paths for changed in incoming_paths),
            "incoming baseline overlaps initial TDD authoring")
    return {"before": before, "incoming": incoming, "tree": tree,
            "expected_entries": expected_entries, "incoming_paths": sorted(incoming_paths)}


def apply_merge(checkout, prepared, reviewed_paths, claims, command):
    """Called only inside O/E/P with durable pending child custody; no retry."""
    require(snapshot(checkout, reviewed_paths, claims, command) == prepared["before"],
            "candidate/index CAS drifted before merge")
    command(["merge", "--no-ff", "--no-edit", prepared["incoming"]])
    after = snapshot(checkout, reviewed_paths, claims, command)
    require(command(["show", "-s", "--format=%P", "HEAD"]).decode().strip().split()
            == [prepared["before"]["head"], prepared["incoming"]], "canonical merge parents differ")
    require(command(["rev-parse", "HEAD^{tree}"]).decode().strip() == prepared["tree"]
            and after["index_entries"] == prepared["expected_entries"], "canonical merge tree/index differs")
    require(after["files"] == prepared["before"]["files"]
            and after["index_mode"] == prepared["before"]["index_mode"],
            "initial TDD authoring bytes/modes/index classification changed")
    return {"before_index_sha256": prepared["before"]["index_sha256"],
            "after_index_sha256": after["index_sha256"], "head": after["head"],
            "tree": prepared["tree"], "files": after["files"]}
