"""Private skill artifact references and entrypoint hashes, never bundle membership."""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_support_instruction_sources import (
    _path as _instruction_path,
)
from ai_support.configuration_support_instruction_sources import (
    _SupportInstructionSource,
    _SupportInstructionSources,
)
from ai_support.configuration_support_skill_requirements import (
    _SupportRoleSkillRequirements,
    _SupportSkillRequirements,
)
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

_PREFIX = "configuration_support_skill_artifact_references_"
_JSON_BYTES = 1024 * 1024
_TOTAL_SOURCE_BYTES = 8 * _JSON_BYTES
_ROLES = 30
_SKILLS = 64
_SOURCES = 64
_TYPED_SKILLS = 500
_ARTIFACTS = 200
_FILES = 500


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillArtifactReference:
    """Independent artifact declaration and retained entrypoint content joins."""

    skill_id: str
    artifact_id: str
    artifact_digest: str
    entrypoint: str
    entrypoint_sha256: str
    instruction_artifact_id: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillArtifactReferences:
    """Selected observations, not archive completeness or runtime qualification."""

    skills: tuple[_SupportSkillArtifactReference, ...]
    selected_support_role_ids: tuple[str, ...]
    unchecked_core_role_ids: tuple[str, ...]
    registry_sha256: str
    manifest_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _bytes(raw: object) -> None:
    if type(raw) is not bytes or not 0 < len(raw) <= _JSON_BYTES:
        raise ValueError(_PREFIX + "bytes")


def _snapshot_support_skill_artifact_registry(
    raw_registry: bytes, cancel_event: threading.Event
) -> bytes:
    """Retain the same bounded immutable registry before original-input verification."""
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    _protected_key.check_cancelled(cancel_event)
    return raw_registry


def _object(raw: bytes) -> dict:
    _bytes(raw)
    try:
        value = strict_json(raw)
        if type(value) is not dict:
            raise ValueError
        return value
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "inventory") from None


def _identity(value: object) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(_PREFIX + "inventory")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "inventory") from None
    return value


def _declared_digest(value: object, *, reason: str) -> str:
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ValueError(_PREFIX + reason)
    return value


def _identities(value: object, *, limit: int, cancel_event: threading.Event) -> tuple[str, ...]:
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


def _selection(
    instructions: _SupportInstructionSources,
    requirements: _SupportSkillRequirements,
    cancel_event: threading.Event,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    if type(requirements.roles) is not tuple or len(requirements.roles) > _ROLES:
        raise ValueError(_PREFIX + "selection")
    roles: set[str] = set()
    skills: set[str] = set()
    for role in requirements.roles:
        _protected_key.check_cancelled(cancel_event)
        if type(role) is not _SupportRoleSkillRequirements:
            raise ValueError(_PREFIX + "observations")
        identity = _identity(role.role_id)
        if identity in roles:
            raise ValueError(_PREFIX + "duplicate_identity")
        roles.add(identity)
        skills.update(
            _identities(role.required_skill_ids, limit=_SKILLS, cancel_event=cancel_event)
        )
        if len(skills) > _SKILLS:
            raise ValueError(_PREFIX + "selection")
    selected = _identities(
        instructions.selected_support_role_ids, limit=_ROLES, cancel_event=cancel_event
    )
    required = _identities(
        instructions.required_skill_ids, limit=_SKILLS, cancel_event=cancel_event
    )
    core = _identities(
        requirements.unchecked_core_role_ids, limit=_ROLES, cancel_event=cancel_event
    )
    if (
        roles != set(selected)
        or skills != set(required)
        or roles & set(core)
        or len(roles) + len(core) > _ROLES
    ):
        raise ValueError(_PREFIX + "selection")
    return selected, core, required


def _index(
    value: object, *, key: str, minimum: int, limit: int, cancel_event: threading.Event
) -> dict[str, dict]:
    if type(value) is not list or not minimum <= len(value) <= limit:
        raise ValueError(_PREFIX + "inventory")
    result = {}
    for row in value:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "inventory")
        identity = _identity(row.get(key))
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_identity")
        result[identity] = row
    return result


def _source_path(value: object, *, skill_id: str | None = None) -> str:
    try:
        return _instruction_path(value, skill_id=skill_id)
    except ValueError:
        raise ValueError(_PREFIX + "entrypoint") from None


def _sources(
    instructions: _SupportInstructionSources, cancel_event: threading.Event
) -> dict[str, _SupportInstructionSource]:
    if type(instructions.sources) is not tuple or len(instructions.sources) > _SOURCES:
        raise ValueError(_PREFIX + "observations")
    sources = {}
    artifact_ids = set()
    total = 0
    for source in instructions.sources:
        _protected_key.check_cancelled(cancel_event)
        if type(source) is not _SupportInstructionSource:
            raise ValueError(_PREFIX + "observations")
        path = _source_path(source.source_path)
        identity = _identity(source.artifact_id)
        if path in sources:
            raise ValueError(_PREFIX + "duplicate_path")
        if identity in artifact_ids:
            raise ValueError(_PREFIX + "duplicate_identity")
        _bytes(source.source_bytes)
        total += len(source.source_bytes)
        if total > _TOTAL_SOURCE_BYTES:
            raise ValueError(_PREFIX + "bytes")
        _declared_digest(source.source_sha256, reason="source_digest")
        _declared_digest(source.packaged_source_sha256, reason="source_digest")
        sources[path] = source
        artifact_ids.add(identity)
    return sources


def _file_path(value: object) -> str:
    if (
        type(value) is not str
        or not 0 < len(value) <= 512
        or re.fullmatch(r"[A-Za-z0-9_./-]+", value) is None
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ValueError(_PREFIX + "files")
    return value


def _files(value: object, cancel_event: threading.Event) -> dict[str, str]:
    if type(value) is not list or not 1 <= len(value) <= _FILES:
        raise ValueError(_PREFIX + "files")
    files = {}
    for row in value:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict or row.keys() != {"path", "sha256"}:
            raise ValueError(_PREFIX + "files")
        path = _file_path(row["path"])
        if path in files:
            raise ValueError(_PREFIX + "duplicate_path")
        files[path] = _declared_digest(row["sha256"], reason="files")
    return files


def _check_support_skill_artifact_references(
    *,
    raw_registry: bytes,
    manifest: VerifiedManifest,
    references: ConfigurationReferences,
    instruction_sources: _SupportInstructionSources,
    skill_requirements: _SupportSkillRequirements,
    cancel_event: threading.Event,
) -> _SupportSkillArtifactReferences:
    """Join retained identities, signed artifact references and entrypoint bytes.

    The original-input facade owns authentication. A declared skill bundle and
    an individual instruction carrier remain independent; no membership, other
    file content, archive extraction or current authority is established here.
    """
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    if (
        type(manifest) is not VerifiedManifest
        or type(references) is not ConfigurationReferences
        or type(instruction_sources) is not _SupportInstructionSources
        or type(skill_requirements) is not _SupportSkillRequirements
    ):
        raise ValueError(_PREFIX + "observations")
    registry_sha256 = hashlib.sha256(raw_registry).hexdigest()
    if (
        type(references.registry_sha256) is not str
        or references.registry_sha256 != registry_sha256
        or type(skill_requirements.registry_sha256) is not str
        or skill_requirements.registry_sha256 != registry_sha256
    ):
        raise ValueError(_PREFIX + "registry_digest")
    _bytes(manifest.manifest_bytes)
    manifest_sha256 = hashlib.sha256(manifest.manifest_bytes).hexdigest()
    if (
        type(manifest.manifest_sha256) is not str
        or manifest.manifest_sha256 != manifest_sha256
        or type(references.manifest_sha256) is not str
        or references.manifest_sha256 != manifest_sha256
    ):
        raise ValueError(_PREFIX + "manifest_digest")
    selected, core, required = _selection(instruction_sources, skill_requirements, cancel_event)
    if not selected:
        _protected_key.check_cancelled(cancel_event)
        return _SupportSkillArtifactReferences((), selected, core, registry_sha256, manifest_sha256)

    definitions = _index(
        _object(raw_registry).get("skills"),
        key="skill_id",
        minimum=0,
        limit=_TYPED_SKILLS,
        cancel_event=cancel_event,
    )
    artifacts = _index(
        _object(manifest.manifest_bytes).get("artifacts"),
        key="artifact_id",
        minimum=1,
        limit=_ARTIFACTS,
        cancel_event=cancel_event,
    )
    sources = _sources(instruction_sources, cancel_event)
    observations = []
    for skill_id in required:
        _protected_key.check_cancelled(cancel_event)
        if skill_id not in definitions:
            raise ValueError(_PREFIX + "inventory")
        definition = definitions[skill_id]
        artifact_id = _identity(definition.get("artifact_id"))
        artifact_digest = _declared_digest(definition.get("artifact_digest"), reason="artifact")
        artifact = artifacts.get(artifact_id)
        if (
            artifact is None
            or artifact.get("kind") != "skill_bundle"
            or _declared_digest(artifact.get("digest"), reason="artifact") != artifact_digest
        ):
            raise ValueError(_PREFIX + "artifact")
        files = _files(definition.get("files"), cancel_event)
        entrypoint = _source_path(definition.get("entrypoint"), skill_id=skill_id)
        if entrypoint not in files or entrypoint not in sources:
            raise ValueError(_PREFIX + "entrypoint")
        source = sources[entrypoint]
        entrypoint_sha256 = hashlib.sha256(source.source_bytes).hexdigest()
        if (
            entrypoint_sha256 != source.source_sha256
            or entrypoint_sha256 != source.packaged_source_sha256
            or entrypoint_sha256 != files[entrypoint]
        ):
            raise ValueError(_PREFIX + "source_digest")
        observations.append(
            _SupportSkillArtifactReference(
                skill_id,
                artifact_id,
                artifact_digest,
                entrypoint,
                entrypoint_sha256,
                source.artifact_id,
            )
        )
    _protected_key.check_cancelled(cancel_event)
    return _SupportSkillArtifactReferences(
        tuple(observations), selected, core, registry_sha256, manifest_sha256
    )
