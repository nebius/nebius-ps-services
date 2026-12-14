"""Immutable input bytes with project-confined, offline reference resolution."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import stat
from html.parser import HTMLParser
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


def _markdown_lines(text):
    """Retain raw lines while masking comments and recognizing fenced code."""
    rows = []
    fence = None
    comment = False
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        if fence is not None:
            rows.append((raw, "", "fenced_code"))
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(fence[1]) + r",}\s*", line):
                fence = None
            continue
        visible, offset, had_comment = [], 0, comment
        while offset < len(line):
            if comment:
                end = line.find("-->", offset)
                if end < 0:
                    break
                comment = False
                offset = end + 3
            else:
                start = line.find("<!--", offset)
                if start < 0:
                    visible.append(line[offset:])
                    break
                visible.append(line[offset:start])
                had_comment = comment = True
                offset = start + 4
        content = "".join(visible)
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", content)
        if opening and not (opening[1][0] == "`" and "`" in opening[2]):
            fence = opening[1][0], len(opening[1])
            kind = "fence_start"
        else:
            kind = "comment" if had_comment and not content.strip() else None
        rows.append((raw, content if kind != "fence_start" else "", kind))
    return rows


def _markdown_metadata(text):
    rows = _markdown_lines(text)
    headings, used, seen = [], set(), {}
    for line, (_, content, kind) in enumerate(rows, 1):
        if kind is not None:
            continue
        match = re.fullmatch(r" {0,3}(#{1,6})\s+(.+?)\s*#*", content)
        if match is None:
            continue
        # Keep navigation's existing label normalization and duplicate suffixes.
        label = re.sub(r"[`*_]", "", match[2])
        label = re.sub(r"<[^>]*>", "", label)
        slug = re.sub(r"[^\w\- ]", "", label.lower()).replace(" ", "-")
        number = seen.get(slug, 0)
        anchor = slug + (f"-{number}" if number else "")
        while anchor in used:
            number += 1
            anchor = slug + f"-{number}"
        seen[slug] = number + 1
        used.add(anchor)
        headings.append((len(match[1]), anchor, line))
    visible = "\n".join(content for _, content, kind in rows if kind is None)
    # Attributes belong to actual HTML tags, never comments or fenced examples.
    parser = _MarkdownAnchors()
    parser.feed(visible)
    parser.close()
    return rows, headings, used | parser.found


def markdown_prose(text):
    """Mask comments, fenced code and matched backtick spans, preserving lines.

    This is the validator's declaration surface, not a Markdown renderer.
    A code span closes only with a backtick run of the same length.
    """
    visible = "\n".join(content for _, content, kind in _markdown_lines(text))
    return re.sub(
        r"(?<!`)(`+)(?!`)[\s\S]*?(?<!`)\1(?!`)",
        lambda match: re.sub(r"[^\n]", " ", match[0]),
        visible,
    )


class _MarkdownAnchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = set()

    def handle_starttag(self, tag, attrs):
        self.found.update(value for name, value in attrs if name in {"id", "name"} and value)


def markdown_headings(text):
    """Return navigation anchors and ordered ATX headings outside fences/comments."""
    _, headings, found = _markdown_metadata(text)
    return found, [(level, anchor) for level, anchor, _ in headings]


def markdown_sections(text):
    """Return one-based inclusive sections; parent spans include child sections."""
    rows, headings, _ = _markdown_metadata(text)
    sections, parents = [], []
    for level, anchor, line in headings:
        while parents and sections[parents[-1]]["level"] >= level:
            sections[parents.pop()]["line_end"] = line - 1
        section = {
            "level": level,
            "anchor": anchor,
            "line_start": line,
            "line_end": len(rows),
            "ancestors": [sections[index]["anchor"] for index in parents],
        }
        sections.append(section)
        parents.append(len(sections) - 1)
    return sections


def _markdown_table_lines(rows, heading_lines):
    selected = set()
    for index in range(1, len(rows)):
        if index in selected:
            continue
        _, header, header_kind = rows[index - 1]
        _, delimiter, kind = rows[index]
        if (
            header_kind is not None
            or kind is not None
            or index in heading_lines
            or index + 1 in heading_lines
            or "|" not in header
        ):
            continue
        cells = delimiter.strip().strip("|").split("|")
        if not cells or not all(re.fullmatch(r"\s*:?-{3,}:?\s*", cell) for cell in cells):
            continue
        if len(header.strip().strip("|").split("|")) != len(cells):
            continue
        selected.update((index - 1, index))
        following = index + 1
        while following < len(rows):
            _, content, row_kind = rows[following]
            if row_kind is not None or "|" not in content or following + 1 in heading_lines:
                break
            selected.add(following)
            following += 1
    return selected


def markdown_blocks(text):
    """Partition nonblank lines into raw, nonoverlapping documentation units.

    The preamble uses an empty anchor. Ordinals start at one for each heading
    anchor, including its heading block. Blank lines separate ordinary blocks;
    fenced code and standalone comments retain internal blank lines. This is a
    deterministic ATX/fence/block inventory, not a Markdown rendering engine.
    """
    rows, headings, _ = _markdown_metadata(text)
    heading_lines = {line: anchor for _, anchor, line in headings}
    tables = _markdown_table_lines(rows, heading_lines)
    blocks, ordinals = [], {}
    anchor = ""
    for index, (raw, content, kind) in enumerate(rows):
        line = index + 1
        starts_fence = kind == "fence_start"
        if starts_fence:
            kind = "fenced_code"
        if line in heading_lines:
            anchor, kind = heading_lines[line], "heading"
        elif kind is None:
            if not raw.strip():
                continue
            if index in tables:
                kind = "table"
            elif re.match(r"^ {0,3}(?:[-+*]|\d+[.)])\s+", content) or (
                blocks
                and blocks[-1]["kind"] == "list"
                and blocks[-1]["line_end"] == line - 1
                and re.match(r"^(?: {2,}|\t)\S", content)
            ):
                kind = "list"
            else:
                kind = "prose"
        if (
            blocks
            and kind != "heading"
            and not starts_fence
            and blocks[-1]["anchor"] == anchor
            and blocks[-1]["kind"] == kind
            and blocks[-1]["line_end"] == line - 1
        ):
            blocks[-1]["line_end"] = line
        else:
            ordinals[anchor] = ordinals.get(anchor, 0) + 1
            blocks.append(
                {
                    "anchor": anchor,
                    "ordinal": ordinals[anchor],
                    "kind": kind,
                    "line_start": line,
                    "line_end": line,
                }
            )
    for block in blocks:
        block["text"] = "".join(
            rows[index][0] for index in range(block["line_start"] - 1, block["line_end"])
        )
    return blocks


class Snapshot:
    """Read once for parsing and hashing; re-read only to detect drift at exit."""

    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        documents = self.document_inventory()
        if "docs/contracts/openapi.json" not in documents:
            raise OSError("--project-root must contain docs/contracts/openapi.json")
        active = self.inventory()
        captured = {name: self._read(name) for name in sorted(set(active) | set(documents))}
        self.data = {name: captured[name] for name in active}
        # Historical and hidden documents are evidence, not active schema inputs.
        self.documents = {name: captured[name] for name in documents}
        self.json = {
            name: json.loads(data, object_pairs_hook=unique_object, parse_constant=reject_constant)
            for name, data in self.data.items()
            if name.endswith(".json")
        }

    def document_inventory(self):
        """Every regular document, without the active-input exclusion rules."""
        docs = self.root / "docs"
        if docs.is_symlink():
            raise InvalidInput("Symlink in document inputs: docs")
        names = []
        for path in docs.rglob("*"):
            relative = path.relative_to(self.root).as_posix()
            if path.is_symlink():
                raise InvalidInput(f"Symlink in document inputs: {relative}")
            if not path.resolve().is_relative_to(self.root):
                raise InvalidInput(f"Input outside selected project: {relative}")
            if path.is_file():
                names.append(relative)
        return sorted(names)

    def _read(self, name):
        """Open each component without following links, then capture stable bytes."""
        directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptor = None
        try:
            parts = PurePosixPath(name).parts
            for part in parts[:-1]:
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                )
                os.close(directory)
                directory = child
            descriptor = os.open(
                parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode):
                raise InvalidInput(f"Nonregular validation input: {name}")
            with os.fdopen(descriptor, "rb") as stream:
                descriptor = None
                data = stream.read(before.st_size + 1)
                after = os.fstat(stream.fileno())
            linked = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
            fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
            if len(data) != before.st_size or any(
                getattr(before, field) != getattr(after, field)
                or getattr(before, field) != getattr(linked, field)
                for field in fields
            ):
                raise InvalidInput(f"Validation input changed while reading: {name}")
            return data
        finally:
            if descriptor is not None:
                os.close(descriptor)
            os.close(directory)

    def inventory(self):
        names = []
        for folder in ("docs", "tools/design-validation"):
            if any(
                (self.root / part).is_symlink() for part in (Path(folder), *Path(folder).parents)
            ):
                raise InvalidInput(f"Symlink in validation inputs: {folder}")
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
        captured = self.documents | self.data
        return {name: hashlib.sha256(data).hexdigest() for name, data in sorted(captured.items())}

    def unchanged(self):
        if self.inventory() != sorted(self.data):
            raise InvalidInput("Validation input inventory changed during execution")
        if self.document_inventory() != sorted(self.documents):
            raise InvalidInput("Document input inventory changed during execution")
        for name in sorted(self.documents.keys() | self.data.keys()):
            current = self._read(name)
            if (name in self.data and current != self.data[name]) or (
                name in self.documents and current != self.documents[name]
            ):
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
