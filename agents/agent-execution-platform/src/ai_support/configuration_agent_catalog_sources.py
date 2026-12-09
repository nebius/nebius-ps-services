"""Private exact catalog-source observations, without compiled-catalog authority."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ai_support import _protected_key
from ai_support.contracts import strict_json

_LIMIT = 1024 * 1024
_CORE_PATHS = ("agent-templates.json", "capabilities.json")
_SUPPORT_PATH = "support-agent-skills/catalog.json"
_PATHS = frozenset((*_CORE_PATHS, _SUPPORT_PATH))
_PREFIX = "configuration_agent_catalog_sources_"


@dataclass(frozen=True, slots=True, repr=False)
class _AgentCatalogSource:
    """One authenticated raw source, not a compiled role or tool grant."""

    source_path: str
    artifact_id: str
    source_bytes: bytes
    source_sha256: str
    packaged_source_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _AgentCatalogSources:
    """Selected source declarations, never complete closure or current authority."""

    sources: tuple[_AgentCatalogSource, ...]
    selected_core_role_ids: tuple[str, ...]
    selected_support_role_ids: tuple[str, ...]
    declared_role_catalog_digest: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _bytes(raw: object) -> None:
    if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
        raise ValueError(_PREFIX + "bytes")


def _source_map(value: object, capture: dict[str, bytes] | None = None) -> None:
    if type(value) is not dict or not 2 <= len(value) <= 3:
        raise ValueError(_PREFIX + "sources")
    try:
        total = 0
        keys = set()
        for count, (path, raw) in enumerate(value.items(), 1):
            if count > 3 or type(path) is not str or path not in _PATHS:
                raise ValueError
            _bytes(raw)
            total += len(raw)
            if total > 3 * _LIMIT:
                raise ValueError
            keys.add(path)
            if capture is not None:
                capture[path] = raw
        if not set(_CORE_PATHS) <= keys:
            raise ValueError
    except (ValueError, RuntimeError):
        raise ValueError(_PREFIX + "sources") from None


def _snapshot_agent_catalog_inputs(
    *,
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    cancel_event: threading.Event,
) -> tuple[dict[str, bytes], bytes]:
    """Detach concrete bounded inputs before any packaged read or signature path."""
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    sources: dict[str, bytes] = {}
    _source_map(raw_agent_catalog_sources_by_path, sources)
    _protected_key.check_cancelled(cancel_event)
    return sources, raw_registry


def _object(raw: bytes) -> dict:
    _bytes(raw)
    try:
        value = strict_json(raw)
        if type(value) is not dict:
            raise ValueError
        return value
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "json") from None


def _role_id(value: object) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(_PREFIX + "roles")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "roles") from None
    return value


def _roles(raw: bytes, *, templates: bool = False) -> dict[str, dict]:
    value = _object(raw)
    rows = value.get("templates" if templates else "roles")
    if type(rows) is not list:
        raise ValueError(_PREFIX + "roles")
    result = {}
    for row in rows:
        if type(row) is not dict:
            raise ValueError(_PREFIX + "roles")
        if templates:
            if type(row.get("subsystem")) is not str:
                raise ValueError(_PREFIX + "roles")
            if row["subsystem"] != "core":
                continue
        identity = _role_id(row.get("role_id"))
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_role")
        result[identity] = row
    return result


def _required_paths(core: dict[str, dict], roles: dict[str, dict]) -> set[str]:
    return set(_CORE_PATHS) | ({_SUPPORT_PATH} if roles.keys() - core.keys() else set())


def _file_identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_nlink,
    )


def _directory_identity(value: os.stat_result) -> tuple[int, ...]:
    # Sibling writes need not change this fixed resource's directory identity.
    return value.st_dev, value.st_ino, value.st_mode


def _read_agent_catalog_resource(
    *, data: Path, source_path: str, cancel_event: threading.Event
) -> bytes:
    """Read a fixed leaf through no-follow directory descriptors, never a fallback."""
    _protected_key.check_cancelled(cancel_event)
    if source_path not in _PATHS or not data.is_absolute():
        raise ValueError(_PREFIX + "resource")
    directories: list[tuple[str, int | None, int, os.stat_result]] = []
    parent = None
    try:
        components = (data.anchor, *data.parts[1:], *source_path.split("/")[:-1])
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
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _LIMIT:
            raise ValueError
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            if _file_identity(os.fstat(descriptor)) != _file_identity(before):
                raise ValueError
            chunks = []
            size = 0
            while True:
                _protected_key.check_cancelled(cancel_event)
                chunk = os.read(descriptor, min(64 * 1024, _LIMIT + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > _LIMIT:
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


def _capture_agent_catalog_resources(
    *,
    data: Path,
    sources: dict[str, bytes],
    raw_registry: bytes,
    cancel_event: threading.Event,
) -> dict[str, bytes]:
    """Select support only from the same detached registry and captured core IDs."""
    _protected_key.check_cancelled(cancel_event)
    _source_map(sources)
    packaged = {
        path: _read_agent_catalog_resource(data=data, source_path=path, cancel_event=cancel_event)
        for path in _CORE_PATHS
    }
    core = _roles(packaged["agent-templates.json"], templates=True)
    roles = _roles(raw_registry)
    required = _required_paths(core, roles)
    if sources.keys() != required:
        raise ValueError(_PREFIX + "required_sources")
    if _SUPPORT_PATH in required:
        packaged[_SUPPORT_PATH] = _read_agent_catalog_resource(
            data=data, source_path=_SUPPORT_PATH, cancel_event=cancel_event
        )
    _protected_key.check_cancelled(cancel_event)
    return packaged


def _check_agent_catalog_sources(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_registry: bytes,
    registry_artifact_id: str,
    sources: dict[str, bytes],
    packaged_sources: dict[str, bytes],
    cancel_event: threading.Event,
) -> _AgentCatalogSources:
    """Check owner-authenticated content; this pure helper cannot authenticate it."""
    _protected_key.check_cancelled(cancel_event)
    _source_map(sources)
    _source_map(packaged_sources)
    if sources.keys() != packaged_sources.keys():
        raise ValueError(_PREFIX + "required_sources")
    for path in sorted(sources):
        _protected_key.check_cancelled(cancel_event)
        _object(sources[path])
        _object(packaged_sources[path])
        if sources[path] != packaged_sources[path]:
            raise ValueError(_PREFIX + "snapshot")
    core = _roles(packaged_sources["agent-templates.json"], templates=True)
    roles = _roles(raw_registry)
    required = _required_paths(core, roles)
    if sources.keys() != required:
        raise ValueError(_PREFIX + "required_sources")
    support = _roles(packaged_sources[_SUPPORT_PATH]) if _SUPPORT_PATH in required else {}
    if core.keys() & support.keys():
        raise ValueError(_PREFIX + "role_collision")
    if roles.keys() - (core.keys() | support.keys()):
        raise ValueError(_PREFIX + "unknown_role")
    profile = _object(profile_bytes)
    manifest = _object(raw_manifest)
    try:
        declared = profile["spec"]["role_catalog_digest"]
        if type(declared) is not str or re.fullmatch(r"[a-f0-9]{64}", declared) is None:
            raise ValueError
        if any(row.get("catalog_digest") != declared for row in roles.values()):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError(_PREFIX + "declared_digest") from None

    observations = []
    try:
        _role_id(registry_artifact_id)
        artifacts = manifest["artifacts"]
        if type(artifacts) is not list or not 1 <= len(artifacts) <= 200:
            raise ValueError
        identities = set()
        for artifact in artifacts:
            if type(artifact) is not dict:
                raise ValueError
            identity = _role_id(artifact["artifact_id"])
            if identity in identities:
                raise ValueError
            identities.add(identity)
        if registry_artifact_id not in identities:
            raise ValueError
        used = {registry_artifact_id}
        for path in sorted(sources):
            _protected_key.check_cancelled(cancel_event)
            digest = hashlib.sha256(sources[path]).hexdigest()
            kind, family = (
                ("skill_bundle", "skill_bundle:aep-skills")
                if path == _SUPPORT_PATH
                else ("policy", "policy:aep-policy")
            )
            selected = [
                row for row in artifacts if row["catalog_id"] == family and row["digest"] == digest
            ]
            if len(selected) != 1:
                raise ValueError
            artifact = selected[0]
            if artifact["artifact_id"] in used or any(
                artifact[key] != expected
                for key, expected in (
                    ("kind", kind),
                    ("origin", "first_party"),
                    ("transport", "https"),
                    ("digest_kind", "blob"),
                )
            ):
                raise ValueError
            used.add(artifact["artifact_id"])
            observations.append(
                _AgentCatalogSource(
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
    return _AgentCatalogSources(
        tuple(observations),
        tuple(sorted(roles.keys() & core.keys())),
        tuple(sorted(roles.keys() & support.keys())),
        declared,
    )
