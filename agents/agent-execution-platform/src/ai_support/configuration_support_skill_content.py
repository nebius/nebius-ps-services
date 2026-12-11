"""Curated mandatory Markdown identity, without runtime or whole-bundle admission."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_support_instruction_sources import (
    _path as _instruction_path,
)
from ai_support.configuration_support_instruction_sources import (
    _SupportInstructionSource,
    _SupportInstructionSources,
)
from ai_support.configuration_support_skill_archives import (
    _SupportSkillArchive,
    _SupportSkillArchiveBundle,
    _SupportSkillArchiveFile,
    _SupportSkillArchives,
)
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

_PREFIX = "configuration_support_skill_content_"
_FILE_BYTES = 1024 * 1024
_TOTAL_SOURCE_BYTES = 8 * _FILE_BYTES
_SKILLS = 64
_SOURCES = 64
_ROLES = 30
_FILES = 500
_HEADER_BYTES = 8192


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillContentFile:
    path: str
    sha256: str
    size_bytes: int
    instruction_artifact_id: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillContentEntry:
    skill_id: str
    version: str
    native_name: str
    description: str
    artifact_id: str
    artifact_digest: str
    entrypoint: str
    files: tuple[_SupportSkillContentFile, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillContent:
    skills: tuple[_SupportSkillContentEntry, ...]
    selected_support_role_ids: tuple[str, ...]
    unchecked_core_role_ids: tuple[str, ...]
    unarchived_required_reference_paths: tuple[str, ...]
    registry_sha256: str
    manifest_sha256: str
    profile_id: str = field(default="curated-mandatory-markdown-v1", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _bytes(value: object) -> None:
    if type(value) is not bytes or not 0 < len(value) <= _FILE_BYTES:
        raise ValueError(_PREFIX + "bytes")


def _identity(value: object) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(_PREFIX + "identity")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "identity") from None
    return value


def _digest(value: object) -> str:
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ValueError(_PREFIX + "digest")
    return value


def _size(value: object, limit: int, *, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= limit:
        raise ValueError(_PREFIX + "size")
    return value


def _path(value: object) -> str:
    try:
        return _instruction_path(value)
    except ValueError:
        raise ValueError(_PREFIX + "path") from None


def _identities(value: object, limit: int, cancel_event: threading.Event) -> tuple[str, ...]:
    if type(value) is not tuple or len(value) > limit:
        raise ValueError(_PREFIX + "selection")
    result = set()
    for item in value:
        _protected_key.check_cancelled(cancel_event)
        identity = _identity(item)
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_identity")
        result.add(identity)
    return tuple(sorted(result))


def _snapshot_support_skill_content(raw_registry: bytes, cancel_event: threading.Event) -> bytes:
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    _protected_key.check_cancelled(cancel_event)
    return raw_registry


def _definitions(raw: bytes, cancel_event: threading.Event) -> dict[str, dict]:
    try:
        value = strict_json(raw)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "inventory") from None
    if type(value) is not dict:
        raise ValueError(_PREFIX + "inventory")
    rows = value.get("skills")
    if type(rows) is not list or len(rows) > 500:
        raise ValueError(_PREFIX + "inventory")
    definitions = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "inventory")
        identity = _identity(row.get("skill_id"))
        if identity in definitions:
            raise ValueError(_PREFIX + "duplicate_identity")
        definitions[identity] = row
    return definitions


def _sources(
    instructions: _SupportInstructionSources, cancel_event: threading.Event
) -> dict[str, _SupportInstructionSource]:
    if type(instructions.sources) is not tuple or len(instructions.sources) > _SOURCES:
        raise ValueError(_PREFIX + "sources")
    sources = {}
    carriers = set()
    total = 0
    for source in instructions.sources:
        _protected_key.check_cancelled(cancel_event)
        if type(source) is not _SupportInstructionSource:
            raise ValueError(_PREFIX + "observations")
        path = _path(source.source_path)
        carrier = _identity(source.artifact_id)
        if path in sources or carrier in carriers:
            raise ValueError(_PREFIX + "duplicate_source")
        _bytes(source.source_bytes)
        total += len(source.source_bytes)
        if total > _TOTAL_SOURCE_BYTES:
            raise ValueError(_PREFIX + "bytes")
        digest = hashlib.sha256(source.source_bytes).hexdigest()
        if (
            _digest(source.source_sha256) != digest
            or _digest(source.packaged_source_sha256) != digest
        ):
            raise ValueError(_PREFIX + "source_digest")
        sources[path] = source
        carriers.add(carrier)
    return sources


def _selection(
    archives: _SupportSkillArchives,
    instructions: _SupportInstructionSources,
    cancel_event: threading.Event,
) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, _SupportSkillArchive], tuple[str, ...]]:
    selected = _identities(archives.selected_support_role_ids, _ROLES, cancel_event)
    core = _identities(archives.unchecked_core_role_ids, _ROLES, cancel_event)
    if (
        selected != _identities(instructions.selected_support_role_ids, _ROLES, cancel_event)
        or set(selected) & set(core)
        or len(selected) + len(core) > _ROLES
        or type(archives.skills) is not tuple
        or len(archives.skills) > _SKILLS
    ):
        raise ValueError(_PREFIX + "selection")
    skills = {}
    for skill in archives.skills:
        _protected_key.check_cancelled(cancel_event)
        if type(skill) is not _SupportSkillArchive:
            raise ValueError(_PREFIX + "observations")
        identity = _identity(skill.skill_id)
        if identity in skills:
            raise ValueError(_PREFIX + "duplicate_identity")
        if _path(skill.entrypoint) != "skills/" + identity + "/SKILL.md":
            raise ValueError(_PREFIX + "entrypoint")
        _identity(skill.artifact_id)
        _digest(skill.artifact_digest)
        _digest(skill.entrypoint_sha256)
        _identity(skill.instruction_artifact_id)
        skills[identity] = skill
    required = _identities(instructions.required_skill_ids, _SKILLS, cancel_event)
    references = _identities(instructions.required_reference_paths, _SOURCES, cancel_event)
    for path in references:
        _protected_key.check_cancelled(cancel_event)
        _path(path)
    if set(skills) != set(required) or (not selected and (skills or references)):
        raise ValueError(_PREFIX + "selection")
    return selected, core, skills, references


def _archive_files(
    skill: _SupportSkillArchive, cancel_event: threading.Event
) -> dict[str, _SupportSkillArchiveFile]:
    if type(skill.files) is not tuple or not 1 <= len(skill.files) <= _FILES:
        raise ValueError(_PREFIX + "files")
    files = {}
    prefix = "skills/" + skill.skill_id + "/"
    for file in skill.files:
        _protected_key.check_cancelled(cancel_event)
        if type(file) is not _SupportSkillArchiveFile:
            raise ValueError(_PREFIX + "observations")
        path = _path(file.path)
        if not path.startswith(prefix) or path in files:
            raise ValueError(_PREFIX + "files")
        if path != skill.entrypoint and not path.startswith(prefix + "references/"):
            raise ValueError(_PREFIX + "unsupported_file")
        _digest(file.sha256)
        _size(file.size_bytes, _FILE_BYTES)
        files[path] = file
    if skill.entrypoint not in files:
        raise ValueError(_PREFIX + "entrypoint")
    return files


def _bundles(
    archives: _SupportSkillArchives,
    skills: dict[str, _SupportSkillArchive],
    files: dict[str, dict[str, _SupportSkillArchiveFile]],
    cancel_event: threading.Event,
) -> None:
    if type(archives.bundles) is not tuple or len(archives.bundles) > _SKILLS:
        raise ValueError(_PREFIX + "bundles")
    groups: dict[str, set[str]] = {}
    for identity, skill in skills.items():
        _protected_key.check_cancelled(cancel_event)
        groups.setdefault(skill.artifact_id, set()).add(identity)
    seen = set()
    members = 0
    compressed = 0
    accounted = 0
    for bundle in archives.bundles:
        _protected_key.check_cancelled(cancel_event)
        if type(bundle) is not _SupportSkillArchiveBundle:
            raise ValueError(_PREFIX + "observations")
        identity = _identity(bundle.artifact_id)
        digest = _digest(bundle.artifact_digest)
        selected = _identities(bundle.selected_skill_ids, _SKILLS, cancel_event)
        if identity in seen or identity not in groups or set(selected) != groups[identity]:
            raise ValueError(_PREFIX + "bundles")
        seen.add(identity)
        compressed_size = _size(bundle.compressed_bytes, 4 * _FILE_BYTES, minimum=1)
        expanded_size = _size(bundle.expanded_bytes, 16 * _FILE_BYTES, minimum=1)
        regular = _size(bundle.regular_file_count, 4096)
        directories = _size(bundle.directory_count, 4096)
        selected_count = 0
        for skill_id in selected:
            _protected_key.check_cancelled(cancel_event)
            if skills[skill_id].artifact_digest != digest:
                raise ValueError(_PREFIX + "bundles")
            selected_count += len(files[skill_id])
            for file in files[skill_id].values():
                _protected_key.check_cancelled(cancel_event)
                accounted += file.size_bytes
        if regular < selected_count:
            raise ValueError(_PREFIX + "bundles")
        members += regular + directories
        compressed += compressed_size
        accounted += compressed_size + expanded_size
    if (
        seen != groups.keys()
        or compressed > 8 * _FILE_BYTES
        or _size(archives.inspected_members, 4096) != members
        or _size(archives.budgeted_bytes, 16 * _FILE_BYTES) < accounted
        or (not groups and (archives.inspected_members or archives.budgeted_bytes))
    ):
        raise ValueError(_PREFIX + "bundles")


def _declared_files(
    definition: dict, skill: _SupportSkillArchive, cancel_event: threading.Event
) -> str:
    if (
        definition.get("artifact_id") != skill.artifact_id
        or definition.get("artifact_digest") != skill.artifact_digest
        or definition.get("entrypoint") != skill.entrypoint
        or definition.get("content_kind") != "instruction_only"
    ):
        raise ValueError(_PREFIX + "definition")
    version = _identity(definition.get("version"))
    rows = definition.get("files")
    if type(rows) is not list or not 1 <= len(rows) <= _FILES:
        raise ValueError(_PREFIX + "files")
    declarations = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict or row.keys() != {"path", "sha256"}:
            raise ValueError(_PREFIX + "files")
        path = _path(row["path"])
        if path in declarations:
            raise ValueError(_PREFIX + "duplicate_path")
        declarations[path] = _digest(row["sha256"])
    if declarations != {file.path: file.sha256 for file in skill.files}:
        raise ValueError(_PREFIX + "files")
    return version


def _controls(text: str, cancel_event: threading.Event, *, multiline: bool) -> None:
    allowed = {9, 10, 13} if multiline else set()
    for start in range(0, len(text), 8192):
        _protected_key.check_cancelled(cancel_event)
        if any(
            (ord(character) < 32 and ord(character) not in allowed) or 127 <= ord(character) <= 159
            for character in text[start : start + 8192]
        ):
            raise ValueError(_PREFIX + "text")


def _text(raw: bytes, cancel_event: threading.Event) -> str:
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "text") from None
    if not text or text.startswith(("\ufeff", "#!")):
        raise ValueError(_PREFIX + "text")
    _controls(text, cancel_event, multiline=True)
    return text


def _native_header(text: str, skill_id: str, cancel_event: threading.Event) -> tuple[str, str]:
    lines = text.split("\n", 4)
    if (
        len(lines) != 5
        or lines[0] != "---"
        or lines[3] != "---"
        or not lines[1].startswith("name: ")
        or not lines[2].startswith("description: ")
        or sum(len(line.encode("utf-8")) + 1 for line in lines[:4]) > _HEADER_BYTES
        or not lines[4].strip()
    ):
        raise ValueError(_PREFIX + "header")
    name = lines[1][6:]
    if (
        not 1 <= len(name) <= 64
        or re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) is None
        or name != skill_id
    ):
        raise ValueError(_PREFIX + "native_name")
    try:
        description = json.loads(lines[2][13:])
        if type(description) is not str or not 1 <= len(description) <= 1024:
            raise ValueError
        description.encode("utf-8", errors="strict")
        if not description.strip():
            raise ValueError
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "description") from None
    _controls(description, cancel_event, multiline=False)
    _protected_key.check_cancelled(cancel_event)
    return name, description


def _check_support_skill_content(
    *,
    raw_registry: bytes,
    manifest: VerifiedManifest,
    archives: _SupportSkillArchives,
    instruction_sources: _SupportInstructionSources,
    cancel_event: threading.Event,
) -> _SupportSkillContent:
    """Qualify only exact retained reviewed mandatory Markdown in selected skills."""
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    if (
        type(manifest) is not VerifiedManifest
        or type(archives) is not _SupportSkillArchives
        or type(instruction_sources) is not _SupportInstructionSources
    ):
        raise ValueError(_PREFIX + "observations")
    registry_sha256 = hashlib.sha256(raw_registry).hexdigest()
    if _digest(archives.registry_sha256) != registry_sha256:
        raise ValueError(_PREFIX + "registry_digest")
    _bytes(manifest.manifest_bytes)
    manifest_sha256 = hashlib.sha256(manifest.manifest_bytes).hexdigest()
    if (
        _digest(archives.manifest_sha256) != manifest_sha256
        or _digest(manifest.manifest_sha256) != manifest_sha256
    ):
        raise ValueError(_PREFIX + "manifest_digest")
    selected, core, skills, references = _selection(archives, instruction_sources, cancel_event)
    sources = _sources(instruction_sources, cancel_event)
    expected = {skill.entrypoint for skill in skills.values()} | set(references)
    if sources.keys() != expected:
        raise ValueError(_PREFIX + "source_coverage")
    files = {}
    for identity, skill in skills.items():
        _protected_key.check_cancelled(cancel_event)
        files[identity] = _archive_files(skill, cancel_event)
    _bundles(archives, skills, files, cancel_event)
    if not selected:
        _protected_key.check_cancelled(cancel_event)
        return _SupportSkillContent((), selected, core, (), registry_sha256, manifest_sha256)
    definitions = _definitions(raw_registry, cancel_event)
    entries = []
    names = set()
    for identity in sorted(skills):
        _protected_key.check_cancelled(cancel_event)
        skill = skills[identity]
        definition = definitions.get(identity)
        if definition is None:
            raise ValueError(_PREFIX + "definition")
        version = _declared_files(definition, skill, cancel_event)
        prefix = "skills/" + identity + "/"
        required = {path for path in sources if path.startswith(prefix)}
        if files[identity].keys() != required:
            raise ValueError(_PREFIX + "file_coverage")
        observations = []
        native_name = description = ""
        for path in sorted(required):
            _protected_key.check_cancelled(cancel_event)
            source = sources[path]
            file = files[identity][path]
            if file.sha256 != source.source_sha256 or file.size_bytes != len(source.source_bytes):
                raise ValueError(_PREFIX + "file_digest")
            text = _text(source.source_bytes, cancel_event)
            if path == skill.entrypoint:
                if (
                    skill.entrypoint_sha256 != source.source_sha256
                    or skill.instruction_artifact_id != source.artifact_id
                ):
                    raise ValueError(_PREFIX + "entrypoint")
                native_name, description = _native_header(text, identity, cancel_event)
                if native_name in names:
                    raise ValueError(_PREFIX + "duplicate_native_name")
                names.add(native_name)
            observations.append(
                _SupportSkillContentFile(path, file.sha256, file.size_bytes, source.artifact_id)
            )
        entries.append(
            _SupportSkillContentEntry(
                identity,
                version,
                native_name,
                description,
                skill.artifact_id,
                skill.artifact_digest,
                skill.entrypoint,
                tuple(observations),
            )
        )
    unarchived = []
    for path in references:
        _protected_key.check_cancelled(cancel_event)
        if path.split("/")[1] not in skills:
            unarchived.append(path)
    _protected_key.check_cancelled(cancel_event)
    return _SupportSkillContent(
        tuple(entries), selected, core, tuple(unarchived), registry_sha256, manifest_sha256
    )
