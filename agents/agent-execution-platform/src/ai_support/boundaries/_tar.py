"""Bounded raw TAR traversal shared by independent inspection policies."""

from __future__ import annotations

import io
import tarfile
from collections.abc import Iterator

from ._common import Budget, Denied, relative_name, require


def tar_members(
    data: bytes, budget: Budget, depth: int, location: str
) -> Iterator[tuple[tarfile.TarInfo, str, bytes, str]]:
    """Yield inspected members; callers must consume through the padding check.

    This reader never extracts files or interprets member content. Policy such
    as credential classification and nested archive inspection stays with callers.
    """
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        for entry in archive:
            place = budget.member(depth + 1)
            name = entry.name.rstrip("/") if entry.isdir() else entry.name
            require(relative_name(name), "UNSAFE_PATH", place)
            require(name not in seen, "UNSAFE_PATH", place)
            seen.add(name)
            require(entry.isfile() or entry.isdir(), "UNSAFE_PATH", place)
            require(not entry.sparse, "UNINSPECTABLE", place)
            if entry.isdir():
                require(entry.size == 0, "UNINSPECTABLE", place)
                content = b""
            else:
                budget.size(entry.size, place)
                source = archive.extractfile(entry)
                if source is None:
                    raise Denied("UNINSPECTABLE", place)
                with source:
                    content = source.read(budget.remaining + 1)
                budget.take(len(content), place)
                require(len(content) == entry.size, "UNINSPECTABLE", place)
            yield entry, name, content, place
        # Iteration stops at a zero or invalid header. Only complete zero
        # padding may remain; never silently accept a concatenated archive.
        padding = memoryview(data)[archive.offset :]
        require(
            len(padding) >= 1024 and len(padding) % 512 == 0 and not any(padding),
            "UNINSPECTABLE",
            location,
        )
