"""Bounded input primitives. No input-derived text reaches diagnostics."""

from __future__ import annotations

import errno
import json
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass

REQUEST_BYTES = 1024 * 1024
DEFAULT_LIMITS = {"max_bytes": 16 * 1024 * 1024, "max_members": 4096, "max_depth": 8}
HARD_LIMITS = {"max_bytes": 64 * 1024 * 1024, "max_members": 10000, "max_depth": 32}


class Denied(Exception):
    def __init__(self, code: str, location: str = "request"):
        self.code = "BOUNDARY_" + code
        self.location = location
        super().__init__(self.code)


def require(condition, code="REQUEST", location="request"):
    if not condition:
        raise Denied(code, location)


def strings(value, *, nonempty=True):
    return (
        isinstance(value, list)
        and (bool(value) or not nonempty)
        and all(isinstance(item, str) and item and "\x00" not in item for item in value)
        and len(set(value)) == len(value)
    )


def relative_name(value):
    return (
        isinstance(value, str)
        and bool(value)
        and "\\" not in value
        and ":" not in value
        and all(ord(character) >= 32 and ord(character) != 127 for character in value)
        and all(part not in {"", ".", ".."} for part in value.split("/"))
    )


def file_map(value):
    require(isinstance(value, dict))
    require(
        all(
            relative_name(k) and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v)
            for k, v in value.items()
        )
    )
    return value


def json_object(content):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result)
            result[key] = value
        return result

    def constant(_):
        raise Denied("REQUEST")

    require(len(content) <= REQUEST_BYTES)
    return json.loads(content.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)


def bounded_request(value):
    """Reject cycles, excessive nesting and non-JSON Python objects before work."""
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 32 and count <= 100000)
        if type(item) is dict:
            require(all(type(key) is str for key in item))
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        else:
            require(item is None or type(item) in {str, bool, int, float})
    require(len(json.dumps(value, allow_nan=False).encode("utf-8")) <= REQUEST_BYTES)


@dataclass
class Budget:
    limits: dict
    bytes_used: int = 0
    members: int = 0

    @classmethod
    def create(cls, limits=None):
        if limits is None:
            return cls(dict(DEFAULT_LIMITS))
        require(isinstance(limits, dict) and set(limits) == set(DEFAULT_LIMITS))
        require(
            all(
                type(value) is int and 0 < value <= HARD_LIMITS[key]
                for key, value in limits.items()
            )
        )
        return cls(dict(limits))

    @property
    def remaining(self):
        return self.limits["max_bytes"] - self.bytes_used

    def size(self, size, location):
        require(0 <= size <= self.remaining, "LIMIT", location)

    def take(self, size, location):
        self.size(size, location)
        self.bytes_used += size

    def member(self, depth):
        self.members += 1
        location = f"input/entry-{self.members}"
        require(
            self.members <= self.limits["max_members"] and depth <= self.limits["max_depth"],
            "LIMIT",
            location,
        )
        return location


def safe_info(info, location):
    require(
        stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
        "UNSAFE_PATH",
        location,
    )


@contextmanager
def opened(path, *, parent=None, location="input"):
    """Pin every directory with O_NOFOLLOW; never block on a special file.

    Requires POSIX descriptor-relative open, as documented in Python 3.12 os.
    No fallback to resolving and then reopening an unchecked pathname.
    """
    require(isinstance(path, str) and path and "\x00" not in path, "UNSAFE_PATH", location)
    require(".." not in path.split("/"), "UNSAFE_PATH", location)
    require(
        os.open in os.supports_dir_fd
        and os.scandir in os.supports_fd
        and all(hasattr(os, flag) for flag in ("O_NOFOLLOW", "O_NONBLOCK", "O_DIRECTORY")),
        "UNINSPECTABLE",
        location,
    )
    descriptors = []
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if parent is None:
            full = os.path.abspath(path)
            descriptor = os.open("/", flags | os.O_DIRECTORY)
            descriptors.append(descriptor)
            parts = full.strip("/").split("/") if full != "/" else []
        else:
            require(relative_name(path) and "/" not in path, "UNSAFE_PATH", location)
            descriptor = parent
            parts = [path]
        for index, part in enumerate(parts):
            directory = index < len(parts) - 1
            descriptor = os.open(
                part, flags | (os.O_DIRECTORY if directory else 0), dir_fd=descriptor
            )
            descriptors.append(descriptor)
        info = os.fstat(descriptor)
        safe_info(info, location)
        yield descriptor, info
    except OSError as error:
        code = "UNSAFE_PATH" if error.errno in {errno.ELOOP, errno.ENOTDIR} else "UNINSPECTABLE"
        raise Denied(code, location) from None
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def read_file(descriptor, info, budget, location):
    require(stat.S_ISREG(info.st_mode), "UNSAFE_PATH", location)
    budget.size(info.st_size, location)
    chunks = []
    length = 0
    while True:
        chunk = os.read(descriptor, min(65536, budget.remaining - length + 1))
        if not chunk:
            break
        length += len(chunk)
        budget.size(length, location)
        chunks.append(chunk)
    after = os.fstat(descriptor)
    require(
        (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)
        == (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
            after.st_nlink,
        ),
        "UNINSPECTABLE",
        location,
    )
    budget.take(length, location)
    return b"".join(chunks)


def entries(descriptor, budget, location):
    names = []
    with os.scandir(descriptor) as stream:
        for entry in stream:
            require(len(names) < budget.limits["max_members"] - budget.members, "LIMIT", location)
            names.append(entry.name)
    return sorted(names)
