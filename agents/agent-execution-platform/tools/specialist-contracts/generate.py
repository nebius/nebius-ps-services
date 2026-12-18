#!/usr/bin/env python3
"""Materialize catalog and instruction sources; --check compares without writes."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
from pathlib import Path

SOURCES = {
    "agent-templates.json": ("profiles", "templates"),
    "capabilities.json": ("skills", "server_families", "tool_profiles"),
    "support-agent-skills/catalog.json": ("roles",),
}
SUPPORT = "support-agent-skills/"


def instruction_path(value: object, skill_id: str | None = None) -> str:
    if (
        type(value) is not str
        or len(value) > 256
        or not value.isascii()
        or not re.fullmatch(
            r"skills/[A-Za-z0-9][A-Za-z0-9_.-]*/(?:[A-Za-z0-9][A-Za-z0-9_.-]*/)*[A-Za-z0-9][A-Za-z0-9_.-]*\.md",
            value,
        )
        or any(part.endswith(".") for part in value.split("/"))
        or skill_id is not None
        and value.split("/")[1] != skill_id
    ):
        raise ValueError("Invalid support instruction path")
    return value


def support_instruction_paths(capabilities: dict, catalog: dict) -> tuple[str, ...]:
    """Select the all-role mandatory union from structured declarations only."""
    skills = {}
    entrypoints = set()
    rows = capabilities.get("skills")
    roles = catalog.get("roles")
    if (
        not isinstance(rows, list)
        or not isinstance(roles, list)
        or len(rows) > 256
        or len(roles) > 256
    ):
        raise ValueError("Invalid support declarations")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid support skill")
        identity = row.get("skill_id")
        if (
            type(identity) is not str
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", identity)
            or identity.endswith(".")
            or identity in skills
        ):
            raise ValueError("Invalid or duplicate support skill")
        path = instruction_path(row.get("entrypoint"), identity)
        dependencies = row.get("depends_on_skill_ids")
        if (
            path in entrypoints
            or row.get("content_kind") != "instruction_only"
            or not isinstance(dependencies, list)
            or any(type(item) is not str for item in dependencies)
            or len(dependencies) != len(set(dependencies))
        ):
            raise ValueError("Invalid support skill declaration")
        skills[identity] = row
        entrypoints.add(path)
    required, references, role_ids = set(), set(), set()
    for role in roles:
        if not isinstance(role, dict):
            raise ValueError("Invalid support role")
        identity = role.get("role_id")
        if type(identity) is not str or not identity or identity in role_ids:
            raise ValueError("Invalid or duplicate support role")
        role_ids.add(identity)
        for field in ("required_skills", "required_references"):
            values = role.get(field)
            if (
                not isinstance(values, list)
                or any(type(value) is not str for value in values)
                or len(values) != len(set(values))
            ):
                raise ValueError("Invalid support role requirements")
        required.update(role["required_skills"])
        for value in role["required_references"]:
            path = instruction_path(value)
            if path.split("/")[1] not in skills:
                raise ValueError("Invalid support reference")
            references.add(path)
    heights, visiting, paths = {}, set(), set(references)

    def visit(identity: str, depth: int) -> int:
        if identity not in skills or identity in visiting or depth > 32:
            raise ValueError("Unknown or cyclic support dependency")
        if identity in heights:
            if depth + heights[identity] > 32:
                raise ValueError("Oversize support dependency depth")
            return heights[identity]
        visiting.add(identity)
        height = 0
        for dependency in skills[identity]["depends_on_skill_ids"]:
            height = max(height, 1 + visit(dependency, depth + 1))
        visiting.remove(identity)
        heights[identity] = height
        paths.add(skills[identity]["entrypoint"])
        if len(heights) > 64 or len(paths) > 64:
            raise ValueError("Oversize support instruction closure")
        return height

    for identity in sorted(required):
        visit(identity, 0)
    if len(paths) > 64:
        raise ValueError("Oversize support instruction closure")
    return tuple(sorted(paths))


def read_instruction(path: Path) -> bytes:
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError("Linked support instruction")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_mode & 0o111
            or not 0 < before.st_size <= 1024 * 1024
        ):
            raise ValueError("Invalid support instruction file")
        content = stream.read(1024 * 1024 + 1)
        after = os.fstat(stream.fileno())
        current = path.stat(follow_symlinks=False)
    fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
    if len(content) != before.st_size or any(
        getattr(value, field) != getattr(before, field)
        for value in (after, current)
        for field in fields
    ):
        raise ValueError("Support instruction changed while reading")
    return content


def projected_instruction_paths(data: Path) -> set[str]:
    root = data / SUPPORT / "skills"
    if any(parent.is_symlink() for parent in (root, *root.parents)):
        raise ValueError("Linked support projection")
    if not root.exists():
        return set()
    if not root.is_dir():
        raise ValueError("Invalid support projection directory")
    paths = set()
    for directory, folders, files in os.walk(root, followlinks=False):
        if any((Path(directory) / name).is_symlink() for name in (*folders, *files)):
            raise ValueError("Linked support projection")
        paths.update(str((Path(directory) / name).relative_to(data)) for name in files)
    return paths


def source_bytes(project: Path) -> dict[str, bytes]:
    # Read and validate every input before creating directories or replacing any output.
    expected = {}
    catalogs = {}
    for name, fields in SOURCES.items():
        content = (project / "docs/contracts" / name).read_bytes()
        catalog = json.loads(content)
        if (
            not isinstance(catalog, dict)
            or type(catalog.get("schema_version")) is not int
            or catalog["schema_version"] < 1
            or any(
                not isinstance(catalog.get(field), list)
                or any(not isinstance(row, dict) for row in catalog[field])
                for field in fields
            )
        ):
            raise ValueError(f"Invalid source catalog: {name}")
        expected[name] = content
        catalogs[name] = catalog
    for name in support_instruction_paths(
        catalogs["capabilities.json"], catalogs[SUPPORT + "catalog.json"]
    ):
        relative = SUPPORT + name
        expected[relative] = read_instruction(project / "docs/contracts" / relative)
    if (
        sum(
            len(content)
            for name, content in expected.items()
            if name.startswith(SUPPORT + "skills/")
        )
        > 8 * 1024 * 1024
    ):
        raise ValueError("Oversize support instruction sources")
    return expected


def generate(project: Path, *, check: bool = False) -> int:
    expected = source_bytes(project)
    data = project / "src/ai_support/data"
    instruction_names = {name for name in expected if name.startswith(SUPPORT + "skills/")}
    extra = projected_instruction_paths(data) - instruction_names
    if extra and not check:
        raise ValueError("Unexpected support projection; review extra files before generation")
    stale = list(sorted(extra))
    for name, content in expected.items():
        output = data / name
        if output.is_symlink() or output.exists() and not output.is_file():
            raise ValueError("Invalid packaged source projection")
        if name in instruction_names and output.exists():
            actual = read_instruction(output)
        elif output.is_file():
            actual = output.read_bytes()
        else:
            actual = None
        if actual == content:
            continue
        stale.append(name)
    if check and stale:
        print(
            "Packaged catalogs/instructions are stale; run tools/specialist-contracts/generate.py"
        )
        return 1
    if not check:
        for name in stale:
            output = data / name
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(expected[name])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Check catalog and instruction inventory/bytes"
    )
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    return generate(project, check=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
