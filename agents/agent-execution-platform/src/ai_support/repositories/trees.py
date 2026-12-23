"""Verify the two Git trees supplied by an isolated importer. No Git or filesystem IO."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_ERROR = "Invalid repository tree"
_NAME = re.compile(rb"[A-Za-z0-9_.-]{1,512}")
_HEX = re.compile("[a-f0-9]+")
_DIRECTORY = b"40000"
_FILES = (b"100644", b"100755")


@dataclass(frozen=True, slots=True)
class TreeLimits:
    """Shared reservation across all expanded views, including repeated objects."""

    max_entries: int
    max_bytes: int

    def __post_init__(self) -> None:
        for value in (self.max_entries, self.max_bytes):
            if type(value) is not int or value <= 0:
                raise ValueError(_ERROR)


def _name(value: bytes) -> None:
    if (
        not _NAME.fullmatch(value)
        or value in (b".", b"..")
        or value.rstrip(b".").lower() == b".git"
    ):
        raise ValueError(_ERROR)


def _paths(values: list[str], limit: int) -> set[str]:
    if type(values) is not list or len(values) > limit:
        raise ValueError(_ERROR)
    paths: set[str] = set()
    for path in values:
        if (
            type(path) is not str
            or not 1 <= len(path) <= 512
            or not path.isascii()
            or path in paths
        ):
            raise ValueError(_ERROR)
        for part in path.encode("ascii").split(b"/"):
            _name(part)
        paths.add(path)
    return paths


@dataclass(slots=True)
class _Reader:
    algorithm: str
    width: int
    entries_left: int
    bytes_left: int

    def read(self, objects: dict[str, bytes], seen: set[str], oid: str, kind: bytes) -> bytes:
        raw = objects.get(oid)
        if type(raw) is not bytes or len(raw) > self.bytes_left:
            raise ValueError(_ERROR)
        self.bytes_left -= len(raw)
        # SHA-1 here only identifies legacy Git objects. The artifact owner
        # separately authenticates the submitted bytes and their SHA-256.
        identity = hashlib.new(self.algorithm, usedforsecurity=False)
        identity.update(kind + b" " + str(len(raw)).encode("ascii") + b"\0")
        identity.update(raw)
        if identity.hexdigest() != oid:
            raise ValueError(_ERROR)
        seen.add(oid)
        return raw

    def inspect(self, root: str, objects: dict[str, bytes]) -> dict[str, tuple[bytes, bytes]]:
        if (
            type(root) is not str
            or len(root) != self.width * 2
            or not _HEX.fullmatch(root)
            or type(objects) is not dict
            or len(objects) > self.entries_left + 1
            or any(type(key) is not str for key in objects)
        ):
            raise ValueError(_ERROR)
        objects = objects.copy()
        seen: set[str] = set()
        paths: dict[str, tuple[bytes, bytes]] = {}
        stack = [(b"", root)]
        while stack:
            prefix, oid = stack.pop()
            raw = self.read(objects, seen, oid, b"tree")
            if prefix and not raw:
                # A nested empty tree would disappear from the file delta.
                raise ValueError(_ERROR)
            names: set[bytes] = set()
            previous = b""
            offset = 0
            while offset < len(raw):
                if self.entries_left == 0:
                    raise ValueError(_ERROR)
                self.entries_left -= 1
                # Six mode digits, a space, at most 512 name bytes, then NUL.
                end = raw.find(b"\0", offset, offset + 520)
                if end < 0 or end + 1 + self.width > len(raw):
                    raise ValueError(_ERROR)
                mode, _, name = raw[offset:end].partition(b" ")
                _name(name)
                path = prefix + name
                directory = mode == _DIRECTORY
                # Git compares a directory as if its name ended with a slash.
                order = name + (b"/" if directory else b"")
                if len(path) > 512 or order <= previous or name in names:
                    raise ValueError(_ERROR)
                previous = order
                names.add(name)
                offset = end + 1 + self.width
                child = raw[end + 1 : offset].hex()
                if directory:
                    stack.append((path + b"/", child))
                elif mode in _FILES:
                    data = self.read(objects, seen, child, b"blob")
                    paths[path.decode("ascii")] = mode, data
                else:
                    raise ValueError(_ERROR)
        if len(objects) != len(seen):
            raise ValueError(_ERROR)
        return paths


def _reader(object_format: str, limits: TreeLimits) -> _Reader:
    if (
        type(object_format) is not str
        or object_format not in ("sha1", "sha256")
        or type(limits) is not TreeLimits
    ):
        raise ValueError(_ERROR)
    return _Reader(
        object_format, 20 if object_format == "sha1" else 32, limits.max_entries, limits.max_bytes
    )


def _delta(
    before: dict[str, tuple[bytes, bytes]], after: dict[str, tuple[bytes, bytes]]
) -> set[str]:
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}


def check_tree_changes(
    *,
    object_format: str,
    base_tree: str,
    base_objects: dict[str, bytes],
    proposed_tree: str,
    proposed_objects: dict[str, bytes],
    changed_paths: list[str],
    write_claims: list[str],
    limits: TreeLimits,
) -> tuple[str, ...]:
    """Check a single assignment's exact file claims against its tree delta."""
    declared = _paths(changed_paths, 10_000)
    if not declared <= _paths(write_claims, 1_000):
        raise ValueError(_ERROR)
    reader = _reader(object_format, limits)
    before = reader.inspect(base_tree, base_objects)
    after = reader.inspect(proposed_tree, proposed_objects)
    actual = _delta(before, after)
    if declared != actual:
        raise ValueError(_ERROR)
    return tuple(sorted(actual))


def check_combined_changes(
    *,
    object_format: str,
    base: tuple[str, dict[str, bytes]],
    previous: tuple[str, dict[str, bytes]],
    candidate: tuple[str, dict[str, bytes]],
    results: list[tuple[str, list[str]]],
    result_objects: tuple[dict[str, bytes], ...],
    limits: TreeLimits,
) -> tuple[str, ...]:
    """Compare each submitted edit to the source, target and combined files.

    The importer supplies uncompressed object bodies keyed by Git ID, with
    a separate closure per root. Nothing is checked out, filtered or executed.
    Commit ancestry, artifact custody and authorization remain external.
    """
    if type(result_objects) is not tuple or len(results) != len(result_objects) or not results:
        raise ValueError(_ERROR)
    reader = _reader(object_format, limits)
    source = reader.inspect(*base)
    target = reader.inspect(*previous)
    combined = reader.inspect(*candidate)
    claimed: set[str] = set()
    for (root, paths), objects in zip(results, result_objects, strict=True):
        names = _paths(paths, 10_000)
        submitted = reader.inspect(root, objects)
        if not names or names & claimed or abs(len(submitted) - len(source)) > len(names):
            raise ValueError(_ERROR)
        if _delta(source, submitted) != names:
            raise ValueError(_ERROR)
        for path in names:
            # Even a passing combined test cannot approve a substituted file,
            # a mode change, or an overwrite of a concurrent target edit.
            if source.get(path) != target.get(path) or submitted.get(path) != combined.get(path):
                raise ValueError(_ERROR)
        claimed.update(names)
    if claimed != _delta(target, combined):
        raise ValueError(_ERROR)
    return tuple(sorted(claimed))
