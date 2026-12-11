"""Private selected instruction content, without execution or catalog admission."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ai_support import _protected_key
from ai_support.configuration_agent_catalog_sources import (
    _AgentCatalogSource,
    _AgentCatalogSources,
    _directory_identity,
    _file_identity,
)
from ai_support.contracts import strict_json

_PREFIX = "configuration_support_instruction_sources_"
_FILE_BYTES = 1024 * 1024
_TOTAL_BYTES = 8 * _FILE_BYTES
_FILES = 64
_CATALOG_ITEMS = 256
_REQUIRED_SKILLS = 64
_DEPENDENCY_DEPTH = 32
_CATALOG_PATHS = frozenset(
    {"agent-templates.json", "capabilities.json", "support-agent-skills/catalog.json"}
)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportInstructionSource:
    """One individually authenticated instruction blob, never executable authority."""

    source_path: str
    artifact_id: str
    source_bytes: bytes
    source_sha256: str
    packaged_source_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportInstructionSources:
    """Selected source observations, not whole-bundle or runtime qualification."""

    sources: tuple[_SupportInstructionSource, ...]
    selected_support_role_ids: tuple[str, ...]
    required_skill_ids: tuple[str, ...]
    required_reference_paths: tuple[str, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportInstructionSelection:
    """Private deterministic selection metadata; no grants or admission flags."""

    selected_support_role_ids: tuple[str, ...]
    required_skill_ids: tuple[str, ...]
    required_reference_paths: tuple[str, ...]
    required_source_paths: tuple[str, ...]


def _identity(value: object) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(_PREFIX + "identity")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "identity") from None
    return value


def _path(value: object, *, skill_id: str | None = None) -> str:
    if type(value) is not str or not 0 < len(value) <= 256 or not value.isascii():
        raise ValueError(_PREFIX + "path")
    parts = value.split("/")
    if (
        len(parts) < 3
        or parts[0] != "skills"
        or not parts[-1].endswith(".md")
        or any(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part) is None or part.endswith(".")
            for part in parts
        )
        or (skill_id is not None and parts[1] != skill_id)
    ):
        raise ValueError(_PREFIX + "path")
    return value


def _bytes(raw: object) -> None:
    if type(raw) is not bytes or not 0 < len(raw) <= _FILE_BYTES:
        raise ValueError(_PREFIX + "bytes")


def _source_map(value: object, capture: dict[str, bytes] | None = None) -> None:
    if type(value) is not dict or len(value) > _FILES:
        raise ValueError(_PREFIX + "sources")
    try:
        total = 0
        for count, (path, raw) in enumerate(value.items(), 1):
            if count > _FILES:
                raise ValueError
            _path(path)
            _bytes(raw)
            total += len(raw)
            if total > _TOTAL_BYTES:
                raise ValueError
            if capture is not None:
                capture[path] = raw
    except (ValueError, RuntimeError):
        raise ValueError(_PREFIX + "sources") from None


def _snapshot_support_instruction_inputs(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    cancel_event: threading.Event,
) -> dict[str, bytes]:
    """Detach bounded concrete bytes before the original authentication owner."""
    _protected_key.check_cancelled(cancel_event)
    sources: dict[str, bytes] = {}
    _source_map(raw_support_instruction_sources_by_path, sources)
    _protected_key.check_cancelled(cancel_event)
    return sources


def _object(raw: bytes) -> dict:
    _bytes(raw)
    try:
        value = strict_json(raw)
        if type(value) is not dict:
            raise ValueError
        return value
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "json") from None


def _catalogs(
    catalog_sources: _AgentCatalogSources,
) -> tuple[dict[str, _AgentCatalogSource], tuple[str, ...]]:
    if (
        type(catalog_sources) is not _AgentCatalogSources
        or type(catalog_sources.sources) is not tuple
        or not 2 <= len(catalog_sources.sources) <= 3
        or type(catalog_sources.selected_support_role_ids) is not tuple
        or len(catalog_sources.selected_support_role_ids) > _CATALOG_ITEMS
    ):
        raise ValueError(_PREFIX + "catalogs")
    selected = tuple(sorted(_identity(role) for role in catalog_sources.selected_support_role_ids))
    if len(set(selected)) != len(selected):
        raise ValueError(_PREFIX + "duplicate_role")
    sources = {}
    for source in catalog_sources.sources:
        if (
            type(source) is not _AgentCatalogSource
            or type(source.source_path) is not str
            or source.source_path not in _CATALOG_PATHS
            or source.source_path in sources
        ):
            raise ValueError(_PREFIX + "catalogs")
        _bytes(source.source_bytes)
        _identity(source.artifact_id)
        sources[source.source_path] = source
    required = {"agent-templates.json", "capabilities.json"}
    if selected:
        required.add("support-agent-skills/catalog.json")
    if sources.keys() != required:
        raise ValueError(_PREFIX + "catalogs")
    return sources, selected


def _identity_list(value: object) -> tuple[str, ...]:
    if type(value) is not list:
        raise ValueError(_PREFIX + "declarations")
    return tuple(_identity(item) for item in value)


def _select_support_instruction_sources(
    *, catalog_sources: _AgentCatalogSources, cancel_event: threading.Event
) -> _SupportInstructionSelection:
    """Derive mandatory paths from authenticated structured declarations only."""
    _protected_key.check_cancelled(cancel_event)
    catalogs, selected = _catalogs(catalog_sources)
    if not selected:
        _protected_key.check_cancelled(cancel_event)
        return _SupportInstructionSelection((), (), (), ())
    capabilities = _object(catalogs["capabilities.json"].source_bytes)
    support = _object(catalogs["support-agent-skills/catalog.json"].source_bytes)
    skill_rows, role_rows = capabilities.get("skills"), support.get("roles")
    if (
        type(skill_rows) is not list
        or len(skill_rows) > _CATALOG_ITEMS
        or type(role_rows) is not list
        or len(role_rows) > _CATALOG_ITEMS
    ):
        raise ValueError(_PREFIX + "catalog_limit")
    skills: dict[str, tuple[str, tuple[str, ...]]] = {}
    entrypoints = set()
    for row in skill_rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict or row.get("content_kind") != "instruction_only":
            raise ValueError(_PREFIX + "skill")
        identity = _identity(row.get("skill_id"))
        entrypoint = _path(row.get("entrypoint"), skill_id=identity)
        dependencies = _identity_list(row.get("depends_on_skill_ids"))
        if identity in skills or entrypoint in entrypoints:
            raise ValueError(_PREFIX + "duplicate_skill")
        skills[identity] = entrypoint, dependencies
        entrypoints.add(entrypoint)
    roles: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
    for row in role_rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "role")
        identity = _identity(row.get("role_id"))
        required_skills = _identity_list(row.get("required_skills"))
        references = row.get("required_references")
        if type(references) is not list:
            raise ValueError(_PREFIX + "declarations")
        required_references = tuple(_path(path) for path in references)
        if identity in roles:
            raise ValueError(_PREFIX + "duplicate_role")
        roles[identity] = required_skills, required_references

    mandatory: set[str] = set()
    references = set()
    for identity in selected:
        _protected_key.check_cancelled(cancel_event)
        if identity not in roles:
            raise ValueError(_PREFIX + "unknown_role")
        mandatory.update(roles[identity][0])
        if len(mandatory) > _REQUIRED_SKILLS:
            raise ValueError(_PREFIX + "required_limit")
        for path in roles[identity][1]:
            if path.split("/")[1] not in skills:
                raise ValueError(_PREFIX + "unknown_reference_skill")
            references.add(path)
            if len(references) > _FILES:
                raise ValueError(_PREFIX + "required_limit")
    required = set()
    visiting = set()
    heights: dict[str, int] = {}

    def visit(identity: str, depth: int) -> int:
        _protected_key.check_cancelled(cancel_event)
        if depth > _DEPENDENCY_DEPTH:
            raise ValueError(_PREFIX + "dependency_depth")
        if identity not in skills:
            raise ValueError(_PREFIX + "unknown_skill")
        if identity in visiting:
            raise ValueError(_PREFIX + "cycle")
        if identity in heights:
            if depth + heights[identity] > _DEPENDENCY_DEPTH:
                raise ValueError(_PREFIX + "dependency_depth")
            return heights[identity]
        required.add(identity)
        if len(required) > _REQUIRED_SKILLS:
            raise ValueError(_PREFIX + "required_limit")
        visiting.add(identity)
        height = max(
            (1 + visit(dependency, depth + 1) for dependency in sorted(set(skills[identity][1]))),
            default=0,
        )
        visiting.remove(identity)
        heights[identity] = height
        return height

    # Depth counts dependency edges: a mandatory root starts at depth zero.
    for identity in sorted(mandatory):
        visit(identity, 0)
    paths = {skills[identity][0] for identity in required} | references
    if len(paths) > _FILES:
        raise ValueError(_PREFIX + "required_limit")
    _protected_key.check_cancelled(cancel_event)
    return _SupportInstructionSelection(
        selected, tuple(sorted(required)), tuple(sorted(references)), tuple(sorted(paths))
    )


def _validate_selection(selection: _SupportInstructionSelection) -> None:
    if type(selection) is not _SupportInstructionSelection:
        raise ValueError(_PREFIX + "selection")
    for values, limit, paths in (
        (selection.selected_support_role_ids, _CATALOG_ITEMS, False),
        (selection.required_skill_ids, _REQUIRED_SKILLS, False),
        (selection.required_reference_paths, _FILES, True),
        (selection.required_source_paths, _FILES, True),
    ):
        if type(values) is not tuple or len(values) > limit:
            raise ValueError(_PREFIX + "selection")
        for value in values:
            _path(value) if paths else _identity(value)
        if tuple(sorted(set(values))) != values:
            raise ValueError(_PREFIX + "selection")
    if not set(selection.required_reference_paths) <= set(selection.required_source_paths):
        raise ValueError(_PREFIX + "selection")
    if not selection.selected_support_role_ids and (
        selection.required_skill_ids
        or selection.required_reference_paths
        or selection.required_source_paths
    ):
        raise ValueError(_PREFIX + "selection")


def _read_support_instruction_resource(
    *, data: Path, source_path: str, cancel_event: threading.Event
) -> bytes:
    """Capture a fixed packaged Markdown leaf; never follow links or execute it."""
    _protected_key.check_cancelled(cancel_event)
    _path(source_path)
    if not data.is_absolute():
        raise ValueError(_PREFIX + "resource")
    directories: list[tuple[str, int | None, int, os.stat_result]] = []
    parent = None
    try:
        components = (
            data.anchor,
            *data.parts[1:],
            "support-agent-skills",
            *source_path.split("/")[:-1],
        )
        for name in components:
            _protected_key.check_cancelled(cancel_event)
            if name in (".", ".."):
                raise ValueError
            before = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(before.st_mode):
                raise ValueError
            descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            directories.append((name, parent, descriptor, before))
            if _directory_identity(os.fstat(descriptor)) != _directory_identity(before):
                raise ValueError
            parent = descriptor
        name = source_path.split("/")[-1]
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_mode & 0o111
            or not 0 < before.st_size <= _FILE_BYTES
        ):
            raise ValueError
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            if _file_identity(os.fstat(descriptor)) != _file_identity(before):
                raise ValueError
            chunks = []
            size = 0
            while True:
                _protected_key.check_cancelled(cancel_event)
                chunk = os.read(descriptor, min(64 * 1024, _FILE_BYTES + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > _FILE_BYTES:
                    raise ValueError
            if (
                size != before.st_size
                or _file_identity(os.fstat(descriptor)) != _file_identity(before)
                or _file_identity(os.stat(name, dir_fd=parent, follow_symlinks=False))
                != _file_identity(before)
            ):
                raise ValueError
            for directory, ancestor, opened, expected in directories:
                if _directory_identity(os.fstat(opened)) != _directory_identity(
                    expected
                ) or _directory_identity(
                    os.stat(directory, dir_fd=ancestor, follow_symlinks=False)
                ) != _directory_identity(expected):
                    raise ValueError
        finally:
            os.close(descriptor)
    except (OSError, ValueError):
        raise ValueError(_PREFIX + "resource") from None
    finally:
        for _, _, descriptor, _ in reversed(directories):
            os.close(descriptor)
    _protected_key.check_cancelled(cancel_event)
    return b"".join(chunks)


def _capture_support_instruction_resources(
    *,
    data: Path,
    selection: _SupportInstructionSelection,
    sources: dict[str, bytes],
    cancel_event: threading.Event,
) -> dict[str, bytes]:
    """Require the exact selected source set before opening any instruction file."""
    _protected_key.check_cancelled(cancel_event)
    _validate_selection(selection)
    _source_map(sources)
    if sources.keys() != set(selection.required_source_paths):
        raise ValueError(_PREFIX + "required_sources")
    packaged = {}
    total = 0
    for path in selection.required_source_paths:
        content = _read_support_instruction_resource(
            data=data, source_path=path, cancel_event=cancel_event
        )
        total += len(content)
        if total > _TOTAL_BYTES:
            raise ValueError(_PREFIX + "bytes")
        packaged[path] = content
    _protected_key.check_cancelled(cancel_event)
    return packaged


def _check_support_instruction_sources(
    *,
    raw_manifest: bytes,
    registry_artifact_id: str,
    catalog_sources: _AgentCatalogSources,
    selection: _SupportInstructionSelection,
    sources: dict[str, bytes],
    packaged_sources: dict[str, bytes],
    cancel_event: threading.Event,
) -> _SupportInstructionSources:
    """Join owner-authenticated selections to individual release source blobs."""
    _protected_key.check_cancelled(cancel_event)
    catalogs, selected = _catalogs(catalog_sources)
    _validate_selection(selection)
    _source_map(sources)
    _source_map(packaged_sources)
    if (
        selected != selection.selected_support_role_ids
        or sources.keys() != set(selection.required_source_paths)
        or packaged_sources.keys() != sources.keys()
    ):
        raise ValueError(_PREFIX + "required_sources")
    for path in selection.required_source_paths:
        if sources[path] != packaged_sources[path]:
            raise ValueError(_PREFIX + "snapshot")
    manifest = _object(raw_manifest)
    observations = []
    try:
        excluded = {_identity(registry_artifact_id)} | {
            _identity(source.artifact_id) for source in catalogs.values()
        }
        if len(excluded) != len(catalogs) + 1:
            raise ValueError
        artifacts = manifest["artifacts"]
        if type(artifacts) is not list or not 1 <= len(artifacts) <= 200:
            raise ValueError
        identities = set()
        for artifact in artifacts:
            if type(artifact) is not dict:
                raise ValueError
            identity = _identity(artifact["artifact_id"])
            if identity in identities:
                raise ValueError
            identities.add(identity)
        if not excluded <= identities:
            raise ValueError
        used = set(excluded)
        for path in selection.required_source_paths:
            _protected_key.check_cancelled(cancel_event)
            digest = hashlib.sha256(sources[path]).hexdigest()
            carriers = [
                row
                for row in artifacts
                if row["catalog_id"] == "skill_bundle:aep-skills" and row["digest"] == digest
            ]
            if len(carriers) != 1:
                raise ValueError
            artifact = carriers[0]
            if artifact["artifact_id"] in used or any(
                artifact[key] != expected
                for key, expected in (
                    ("kind", "skill_bundle"),
                    ("origin", "first_party"),
                    ("transport", "https"),
                    ("digest_kind", "blob"),
                )
            ):
                raise ValueError
            used.add(artifact["artifact_id"])
            observations.append(
                _SupportInstructionSource(
                    path,
                    artifact["artifact_id"],
                    sources[path],
                    digest,
                    hashlib.sha256(packaged_sources[path]).hexdigest(),
                )
            )
    except (KeyError, TypeError, ValueError):
        raise ValueError(_PREFIX + "artifact") from None
    _protected_key.check_cancelled(cancel_event)
    return _SupportInstructionSources(
        tuple(observations),
        selected,
        selection.required_skill_ids,
        selection.required_reference_paths,
    )
