"""Selected signed archive membership, without curated-content or runtime admission."""

from __future__ import annotations

import hashlib
import re
import tarfile
import threading
import zlib
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.boundaries._common import Budget, Denied
from ai_support.boundaries._tar import tar_members
from ai_support.configuration_support_instruction_sources import (
    _path as _instruction_path,
)
from ai_support.configuration_support_instruction_sources import (
    _SupportInstructionSource,
    _SupportInstructionSources,
)
from ai_support.configuration_support_skill_artifact_references import (
    _SupportSkillArtifactReference,
    _SupportSkillArtifactReferences,
)
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

_PREFIX = "configuration_support_skill_archives_"
_JSON_BYTES = 1024 * 1024
_ARCHIVE_BYTES = 4 * _JSON_BYTES
_TOTAL_ARCHIVE_BYTES = 8 * _JSON_BYTES
_TOTAL_SOURCE_BYTES = 8 * _JSON_BYTES
_SKILLS = 64
_ROLES = 30
_PATH_DEPTH = 8
_REGULAR_TYPES = frozenset({b"0", b"\x00"})
_MEMBER_TYPES = _REGULAR_TYPES | {b"5"}


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillArchiveFile:
    path: str
    sha256: str
    size_bytes: int
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillArchive:
    skill_id: str
    artifact_id: str
    artifact_digest: str
    entrypoint: str
    entrypoint_sha256: str
    instruction_artifact_id: str
    files: tuple[_SupportSkillArchiveFile, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillArchiveBundle:
    artifact_id: str
    artifact_digest: str
    selected_skill_ids: tuple[str, ...]
    compressed_bytes: int
    expanded_bytes: int
    regular_file_count: int
    directory_count: int
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillArchives:
    skills: tuple[_SupportSkillArchive, ...]
    bundles: tuple[_SupportSkillArchiveBundle, ...]
    selected_support_role_ids: tuple[str, ...]
    unchecked_core_role_ids: tuple[str, ...]
    registry_sha256: str
    manifest_sha256: str
    budgeted_bytes: int
    inspected_members: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _bytes(value: object, *, limit: int = _JSON_BYTES) -> None:
    if type(value) is not bytes or not 0 < len(value) <= limit:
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


def _archives(value: object, cancel_event: threading.Event) -> dict[str, bytes]:
    if type(value) is not dict or len(value) > _SKILLS:
        raise ValueError(_PREFIX + "archives")
    result = {}
    total = 0
    entries = iter(value.items())
    count = 0
    while True:
        _protected_key.check_cancelled(cancel_event)
        try:
            identity, raw = next(entries)
        except StopIteration:
            break
        except RuntimeError:
            # Catch only dictionary drift, never the cancellation owner's error.
            raise ValueError(_PREFIX + "snapshot") from None
        count += 1
        if count > _SKILLS:
            raise ValueError(_PREFIX + "archives")
        _identity(identity)
        _bytes(raw, limit=_ARCHIVE_BYTES)
        total += len(raw)
        if total > _TOTAL_ARCHIVE_BYTES:
            raise ValueError(_PREFIX + "archives")
        result[identity] = raw
    return result


def _snapshot_support_skill_archives(
    raw_registry: bytes,
    raw_skill_bundle_bytes_by_artifact_id: dict[str, bytes],
    cancel_event: threading.Event,
) -> tuple[bytes, dict[str, bytes]]:
    """Detach bounded concrete archive bytes before the original-input verifier."""
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    archives = _archives(raw_skill_bundle_bytes_by_artifact_id, cancel_event)
    _protected_key.check_cancelled(cancel_event)
    return raw_registry, archives


def _object(raw: bytes) -> dict:
    _bytes(raw)
    try:
        value = strict_json(raw)
        if type(value) is not dict:
            raise ValueError
        return value
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "inventory") from None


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


def _identities(value: object, limit: int, cancel_event: threading.Event) -> tuple[str, ...]:
    if type(value) is not tuple or len(value) > limit:
        raise ValueError(_PREFIX + "selection")
    identities = set()
    for item in value:
        _protected_key.check_cancelled(cancel_event)
        identity = _identity(item)
        if identity in identities:
            raise ValueError(_PREFIX + "duplicate_identity")
        identities.add(identity)
    return tuple(sorted(identities))


def _source_path(value: object, *, skill_id: str | None = None) -> str:
    try:
        return _instruction_path(value, skill_id=skill_id)
    except ValueError:
        raise ValueError(_PREFIX + "entrypoint") from None


def _path(value: object) -> str:
    if (
        type(value) is not str
        or not 0 < len(value) <= 512
        or re.fullmatch(r"[A-Za-z0-9_./-]+", value) is None
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ValueError(_PREFIX + "path")
    return value


def _selection(
    references: _SupportSkillArtifactReferences,
    instructions: _SupportInstructionSources,
    cancel_event: threading.Event,
) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, _SupportSkillArtifactReference]]:
    selected = _identities(references.selected_support_role_ids, _ROLES, cancel_event)
    core = _identities(references.unchecked_core_role_ids, _ROLES, cancel_event)
    if (
        selected != _identities(instructions.selected_support_role_ids, _ROLES, cancel_event)
        or set(selected) & set(core)
        or len(selected) + len(core) > _ROLES
        or type(references.skills) is not tuple
        or len(references.skills) > _SKILLS
    ):
        raise ValueError(_PREFIX + "selection")
    skills = {}
    artifact_digests: dict[str, str] = {}
    for reference in references.skills:
        _protected_key.check_cancelled(cancel_event)
        if type(reference) is not _SupportSkillArtifactReference:
            raise ValueError(_PREFIX + "observations")
        identity = _identity(reference.skill_id)
        artifact_id = _identity(reference.artifact_id)
        digest = _digest(reference.artifact_digest)
        _source_path(reference.entrypoint, skill_id=identity)
        _digest(reference.entrypoint_sha256)
        _identity(reference.instruction_artifact_id)
        if identity in skills:
            raise ValueError(_PREFIX + "duplicate_identity")
        if artifact_id in artifact_digests and artifact_digests[artifact_id] != digest:
            raise ValueError(_PREFIX + "artifact")
        skills[identity] = reference
        artifact_digests[artifact_id] = digest
    if set(skills) != set(_identities(instructions.required_skill_ids, _SKILLS, cancel_event)) or (
        not selected and skills
    ):
        raise ValueError(_PREFIX + "selection")
    return selected, core, skills


def _sources(
    instructions: _SupportInstructionSources, cancel_event: threading.Event
) -> dict[str, _SupportInstructionSource]:
    if type(instructions.sources) is not tuple or len(instructions.sources) > _SKILLS:
        raise ValueError(_PREFIX + "observations")
    sources = {}
    identities = set()
    total = 0
    for source in instructions.sources:
        _protected_key.check_cancelled(cancel_event)
        if type(source) is not _SupportInstructionSource:
            raise ValueError(_PREFIX + "observations")
        path = _source_path(source.source_path)
        identity = _identity(source.artifact_id)
        if path in sources or identity in identities:
            raise ValueError(_PREFIX + "duplicate_source")
        _bytes(source.source_bytes)
        total += len(source.source_bytes)
        if total > _TOTAL_SOURCE_BYTES:
            raise ValueError(_PREFIX + "bytes")
        _digest(source.source_sha256)
        _digest(source.packaged_source_sha256)
        sources[path] = source
        identities.add(identity)
    return sources


def _declared_files(
    definition: dict, reference: _SupportSkillArtifactReference, cancel_event: threading.Event
) -> dict[str, str]:
    if (
        definition.get("artifact_id") != reference.artifact_id
        or definition.get("artifact_digest") != reference.artifact_digest
        or definition.get("entrypoint") != reference.entrypoint
    ):
        raise ValueError(_PREFIX + "definition")
    rows = definition.get("files")
    if type(rows) is not list or not 1 <= len(rows) <= 500:
        raise ValueError(_PREFIX + "files")
    prefix = "skills/" + reference.skill_id + "/"
    files = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict or row.keys() != {"path", "sha256"}:
            raise ValueError(_PREFIX + "files")
        path = _path(row["path"])
        if not path.startswith(prefix):
            raise ValueError(_PREFIX + "namespace")
        if path in files:
            raise ValueError(_PREFIX + "duplicate_path")
        files[path] = _digest(row["sha256"])
    if reference.entrypoint not in files:
        raise ValueError(_PREFIX + "entrypoint")
    return files


def _octal(raw: bytes) -> int:
    before, separator, after = raw.partition(b"\x00")
    if separator and any(byte not in {0, 32} for byte in after):
        raise ValueError(_PREFIX + "header")
    digits = before.strip(b" ")
    if any(byte not in b"01234567" for byte in digits):
        raise ValueError(_PREFIX + "header")
    # Empty conventional numeric fields represent zero; base256 never passes.
    return int(digits, 8) if digits else 0


def _header_text(raw: bytes, *, empty: bool = False) -> str:
    before, separator, after = raw.partition(b"\x00")
    if (separator and any(after)) or (not empty and not before):
        raise ValueError(_PREFIX + "header")
    try:
        return before.decode("ascii", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "header") from None


def _header_path(header: bytes, directory: bool) -> str:
    name = _header_text(header[:100])
    prefix = _header_text(header[345:500], empty=True)
    if directory and name.endswith("/"):
        name = name[:-1]
    _path(name)
    if prefix:
        _path(prefix)
    path = _path(prefix + "/" + name if prefix else name)
    if len(path.split("/")) > _PATH_DEPTH:
        raise ValueError(_PREFIX + "depth")
    return path


def _zero_padding(raw: memoryview, cancel_event: threading.Event) -> None:
    for offset in range(0, len(raw), 65536):
        _protected_key.check_cancelled(cancel_event)
        if any(raw[offset : offset + 65536]):
            raise ValueError(_PREFIX + "padding")


def _physical_members(
    expanded: bytes, budget: Budget, cancel_event: threading.Event
) -> tuple[tuple[str, bytes, int], ...]:
    """Reject physical extensions before tarfile can interpret or skip them."""
    offset = 0
    projection: list[tuple[str, bytes, int]] = []
    paths = {}
    content_bytes = 0
    allowance = budget.limits["max_members"] - budget.members
    while True:
        _protected_key.check_cancelled(cancel_event)
        if len(expanded) - offset < 512:
            raise ValueError(_PREFIX + "header")
        header = expanded[offset : offset + 512]
        if header == b"\x00" * 512:
            tail = memoryview(expanded)[offset:]
            if len(tail) < 1024 or len(tail) % 512:
                raise ValueError(_PREFIX + "padding")
            _zero_padding(tail, cancel_event)
            break
        if len(projection) >= allowance:
            raise ValueError(_PREFIX + "limit")
        if (
            header[257:263] != b"ustar\x00"
            or header[263:265] != b"00"
            or header[156:157] not in _MEMBER_TYPES
            or _octal(header[148:156]) != sum(header[:148]) + 8 * 32 + sum(header[156:])
        ):
            raise ValueError(_PREFIX + "header")
        mode, _, _, size, _, _, _ = (
            _octal(header[start:end])
            for start, end in (
                (100, 108),
                (108, 116),
                (116, 124),
                (124, 136),
                (136, 148),
                (329, 337),
                (337, 345),
            )
        )
        kind = header[156:157]
        if mode & ~0o777 or (kind in _REGULAR_TYPES and mode & 0o111):
            raise ValueError(_PREFIX + "mode")
        if (kind == b"5" and size != 0) or size > _JSON_BYTES:
            raise ValueError(_PREFIX + "member_size")
        path = _header_path(header, kind == b"5")
        if path in paths:
            raise ValueError(_PREFIX + "duplicate_path")
        padded_end = offset + 512 + ((size + 511) // 512) * 512
        if padded_end > len(expanded):
            raise ValueError(_PREFIX + "header")
        _zero_padding(memoryview(expanded)[offset + 512 + size : padded_end], cancel_event)
        content_bytes += size
        budget.size(content_bytes, "archive")
        paths[path] = kind
        projection.append((path, kind, size))
        offset = padded_end
    for path in paths:
        _protected_key.check_cancelled(cancel_event)
        parts = path.split("/")
        if any(
            paths.get("/".join(parts[:index])) in _REGULAR_TYPES for index in range(1, len(parts))
        ):
            raise ValueError(_PREFIX + "path_conflict")
    return tuple(projection)


def _inspect_archive(
    raw: bytes, budget: Budget, cancel_event: threading.Event
) -> tuple[dict[str, bytes], int, int]:
    _protected_key.check_cancelled(cancel_event)
    budget.take(len(raw), "archive")
    if not raw.startswith(b"\x1f\x8b"):
        raise ValueError(_PREFIX + "compression")
    try:
        decoder = zlib.decompressobj(wbits=31)
        expanded = decoder.decompress(raw, budget.remaining + 1)
    except (zlib.error, ValueError, OverflowError):
        raise ValueError(_PREFIX + "compression") from None
    _protected_key.check_cancelled(cancel_event)
    budget.take(len(expanded), "archive")
    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError(_PREFIX + "compression")
    physical = _physical_members(expanded, budget, cancel_event)
    files = {}
    directories = 0
    count = 0
    try:
        for entry, name, content, _ in tar_members(expanded, budget, 0, "archive"):
            _protected_key.check_cancelled(cancel_event)
            if count >= len(physical) or (name, entry.type, entry.size) != physical[count]:
                raise ValueError(_PREFIX + "logical_member")
            if len(_path(name).split("/")) > _PATH_DEPTH or entry.sparse is not None:
                raise ValueError(_PREFIX + "logical_member")
            if entry.mode & ~0o777 or (entry.type in _REGULAR_TYPES and entry.mode & 0o111):
                raise ValueError(_PREFIX + "mode")
            if entry.type == b"5":
                directories += 1
            else:
                files[name] = content
            count += 1
            _protected_key.check_cancelled(cancel_event)
    except (tarfile.TarError, OSError, EOFError, UnicodeError, ValueError, OverflowError):
        raise ValueError(_PREFIX + "archive") from None
    if count != len(physical):
        raise ValueError(_PREFIX + "logical_member")
    _protected_key.check_cancelled(cancel_event)
    return files, len(expanded), directories


def _skill_files(
    reference: _SupportSkillArtifactReference,
    declared: dict[str, str],
    files: dict[str, bytes],
    sources: dict[str, _SupportInstructionSource],
    cancel_event: threading.Event,
) -> tuple[_SupportSkillArchiveFile, ...]:
    prefix = "skills/" + reference.skill_id + "/"
    found = set()
    for path in files:
        _protected_key.check_cancelled(cancel_event)
        if path.startswith(prefix):
            found.add(path)
    if found != declared.keys():
        raise ValueError(_PREFIX + "membership")
    observations = []
    for path in sorted(declared):
        _protected_key.check_cancelled(cancel_event)
        digest = hashlib.sha256(files[path]).hexdigest()
        if digest != declared[path]:
            raise ValueError(_PREFIX + "file_digest")
        observations.append(_SupportSkillArchiveFile(path, digest, len(files[path])))
    source = sources.get(reference.entrypoint)
    if (
        source is None
        or source.artifact_id != reference.instruction_artifact_id
        or files[reference.entrypoint] != source.source_bytes
        or declared[reference.entrypoint] != reference.entrypoint_sha256
        or declared[reference.entrypoint] != source.source_sha256
        or declared[reference.entrypoint] != source.packaged_source_sha256
    ):
        raise ValueError(_PREFIX + "entrypoint")
    return tuple(observations)


def _check_support_skill_archives(
    *,
    raw_registry: bytes,
    raw_skill_bundle_bytes_by_artifact_id: dict[str, bytes],
    manifest: VerifiedManifest,
    artifact_references: _SupportSkillArtifactReferences,
    instruction_sources: _SupportInstructionSources,
    cancel_event: threading.Event,
) -> _SupportSkillArchives:
    """Verify selected namespace content in exact signed, structurally safe archives.

    Unselected members receive structural inspection only. No filesystem writes,
    extraction, content execution, curated eligibility or runtime admission occur.
    """
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    archives = _archives(raw_skill_bundle_bytes_by_artifact_id, cancel_event)
    if (
        type(manifest) is not VerifiedManifest
        or type(artifact_references) is not _SupportSkillArtifactReferences
        or type(instruction_sources) is not _SupportInstructionSources
    ):
        raise ValueError(_PREFIX + "observations")
    registry_sha256 = hashlib.sha256(raw_registry).hexdigest()
    if _digest(artifact_references.registry_sha256) != registry_sha256:
        raise ValueError(_PREFIX + "registry_digest")
    _bytes(manifest.manifest_bytes)
    manifest_sha256 = hashlib.sha256(manifest.manifest_bytes).hexdigest()
    if (
        _digest(manifest.manifest_sha256) != manifest_sha256
        or _digest(artifact_references.manifest_sha256) != manifest_sha256
    ):
        raise ValueError(_PREFIX + "manifest_digest")
    selected, core, references = _selection(artifact_references, instruction_sources, cancel_event)
    needed = {reference.artifact_id for reference in references.values()}
    if archives.keys() != needed:
        raise ValueError(_PREFIX + "archives")
    if not selected:
        _protected_key.check_cancelled(cancel_event)
        return _SupportSkillArchives((), (), selected, core, registry_sha256, manifest_sha256, 0, 0)
    definitions = _index(
        _object(raw_registry).get("skills"),
        key="skill_id",
        minimum=0,
        limit=500,
        cancel_event=cancel_event,
    )
    artifacts = _index(
        _object(manifest.manifest_bytes).get("artifacts"),
        key="artifact_id",
        minimum=1,
        limit=200,
        cancel_event=cancel_event,
    )
    sources = _sources(instruction_sources, cancel_event)
    declarations = {}
    groups: dict[str, list[_SupportSkillArtifactReference]] = {}
    for identity in sorted(references):
        _protected_key.check_cancelled(cancel_event)
        reference = references[identity]
        if identity not in definitions:
            raise ValueError(_PREFIX + "definition")
        declarations[identity] = _declared_files(definitions[identity], reference, cancel_event)
        artifact = artifacts.get(reference.artifact_id)
        if artifact is None or any(
            artifact.get(key) != expected
            for key, expected in (
                ("kind", "skill_bundle"),
                ("catalog_id", "skill_bundle:aep-skills"),
                ("origin", "first_party"),
                ("transport", "https"),
                ("digest_kind", "blob"),
                ("digest", reference.artifact_digest),
            )
        ):
            raise ValueError(_PREFIX + "artifact")
        groups.setdefault(reference.artifact_id, []).append(reference)
    budget = Budget.create()
    skills = []
    bundles = []
    for artifact_id in sorted(groups):
        _protected_key.check_cancelled(cancel_event)
        raw = archives[artifact_id]
        digest = hashlib.sha256(raw).hexdigest()
        group = groups[artifact_id]
        if digest != group[0].artifact_digest:
            raise ValueError(_PREFIX + "artifact_digest")
        try:
            files, expanded_bytes, directories = _inspect_archive(raw, budget, cancel_event)
        except Denied as error:
            raise ValueError(
                _PREFIX + ("limit" if error.code == "BOUNDARY_LIMIT" else "archive")
            ) from None
        for reference in group:
            _protected_key.check_cancelled(cancel_event)
            verified_files = _skill_files(
                reference, declarations[reference.skill_id], files, sources, cancel_event
            )
            skills.append(
                _SupportSkillArchive(
                    reference.skill_id,
                    artifact_id,
                    digest,
                    reference.entrypoint,
                    reference.entrypoint_sha256,
                    reference.instruction_artifact_id,
                    verified_files,
                )
            )
        bundles.append(
            _SupportSkillArchiveBundle(
                artifact_id,
                digest,
                tuple(reference.skill_id for reference in group),
                len(raw),
                expanded_bytes,
                len(files),
                directories,
            )
        )
    _protected_key.check_cancelled(cancel_event)
    return _SupportSkillArchives(
        tuple(sorted(skills, key=lambda skill: skill.skill_id)),
        tuple(bundles),
        selected,
        core,
        registry_sha256,
        manifest_sha256,
        budget.bytes_used,
        budget.members,
    )
