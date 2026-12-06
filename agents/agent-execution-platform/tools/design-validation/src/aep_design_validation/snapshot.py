"""Immutable input bytes with project-confined, offline reference resolution."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import aep_deployment
import aep_deployment.plan

# Exact first-party code executed by the complete-plan predicates. Those functions
# use only their captured arguments and the standard library, with no resource I/O.
DEPLOYMENT_MODULES = {
    "deployment/src/aep_deployment/__init__.py": aep_deployment,
    "deployment/src/aep_deployment/plan.py": aep_deployment.plan,
}


class InvalidInput(ValueError):
    """An input violates the validation contract."""


def reject_constant(value):
    raise InvalidInput("Non-JSON numeric constant: " + value)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidInput(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def pointer(value, fragment):
    fragment = unquote(fragment)
    if fragment and not fragment.startswith("/"):
        raise InvalidInput(f"Unsupported JSON pointer: {fragment}")
    for part in fragment.split("/")[1:]:
        if re.search(r"~(?![01])", part):
            raise InvalidInput(f"Invalid JSON pointer escape: {fragment}")
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise InvalidInput(f"Invalid JSON pointer array index: {fragment}")
            value = value[int(key)]
        else:
            value = value[key]
    return value


class Snapshot:
    """Read once for parsing and hashing; re-read only to detect drift at exit."""

    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        if not (self.root / "docs/contracts/openapi.json").is_file():
            raise OSError("--project-root must contain docs/contracts/openapi.json")
        self.data = {}
        for name in self.inventory():
            self.data[name] = (self.root / name).read_bytes()
        self.json = {
            name: json.loads(data, object_pairs_hook=unique_object, parse_constant=reject_constant)
            for name, data in self.data.items()
            if name.endswith(".json")
        }

    def inventory(self):
        names = []
        for folder in ("docs", "tools/design-validation"):
            for path in (self.root / folder).rglob("*"):
                relative = path.relative_to(self.root)
                if any(
                    p.startswith(".")
                    or p in {"__pycache__", "build", "dist", "design-extractions"}
                    or p.endswith(".egg-info")
                    for p in relative.parts
                ):
                    continue
                if path.is_symlink():
                    raise InvalidInput(f"Symlink in validation inputs: {relative}")
                if not path.is_file() or path.name == "_version.py" or path.suffix == ".pyc":
                    continue
                if not path.resolve().is_relative_to(self.root):
                    raise InvalidInput(f"Input outside selected project: {relative}")
                names.append(relative.as_posix())
        for name in DEPLOYMENT_MODULES:
            path = self.root / name
            if any((self.root / part).is_symlink() for part in (Path(name), *Path(name).parents)):
                raise InvalidInput(f"Symlink in validation inputs: {name}")
            if not path.is_file():
                raise InvalidInput(f"Missing first-party validation input: {name}")
            if not path.resolve().is_relative_to(self.root):
                raise InvalidInput(f"Input outside selected project: {name}")
            names.append(name)
        return sorted(names)

    def path(self, name):
        return SnapshotPath(self, name)

    def load(self, name):
        # Return independent objects because predicates apply synthetic mutations.
        return json.loads(
            self.data["docs/contracts/" + name],
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )

    def hashes(self):
        return {name: hashlib.sha256(data).hexdigest() for name, data in sorted(self.data.items())}

    def unchanged(self):
        if self.inventory() != sorted(self.data):
            raise InvalidInput("Validation input inventory changed during execution")
        for name, data in self.data.items():
            if (self.root / name).read_bytes() != data:
                raise InvalidInput(f"Validation input changed during execution: {name}")

    def resolve(self, source, reference):
        parts = urlsplit(reference)
        if parts.scheme or parts.netloc or parts.query:
            raise InvalidInput(f"Nonlocal reference in {source}: {reference}")
        target = (
            posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(parts.path)))
            if parts.path
            else source
        )
        if target.startswith("../") or target.startswith("/"):
            raise InvalidInput(f"Reference escapes selected project: {reference}")
        if target not in self.data:
            raise InvalidInput(f"Missing input reference: {source} -> {reference}")
        return target, parts.fragment


class SnapshotPath:
    """Small read-only path interface used by project predicate modules."""

    def __init__(self, snapshot, name):
        self.snapshot = snapshot
        self.name_path = posixpath.normpath(name)

    def __truediv__(self, other):
        return SnapshotPath(self.snapshot, posixpath.join(self.name_path, str(other)))

    @property
    def parent(self):
        return SnapshotPath(self.snapshot, posixpath.dirname(self.name_path))

    @property
    def name(self):
        return posixpath.basename(self.name_path)

    def read_bytes(self):
        return self.snapshot.data[self.name_path]

    def read_text(self, *args, **kwargs):
        return self.read_bytes().decode("utf-8")

    def is_file(self):
        return self.name_path in self.snapshot.data

    def is_symlink(self):
        return False

    def exists(self):
        return self.is_file() or any(n.startswith(self.name_path + "/") for n in self.snapshot.data)

    def resolve(self):
        return self

    def is_relative_to(self, other):
        return self.name_path.startswith(other.name_path + "/")

    def glob(self, pattern):
        for name in self.snapshot.data:
            if name.startswith(self.name_path + "/"):
                relative = name[len(self.name_path) + 1 :]
                if PurePosixPath(relative).match(pattern):
                    yield SnapshotPath(self.snapshot, name)

    def __str__(self):
        return self.name_path
