"""Private selected skill requirements, without artifact or runtime admission."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_agent_catalog_sources import _AgentCatalogSource, _AgentCatalogSources
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_support_instruction_sources import (
    _path as _instruction_path,
)
from ai_support.configuration_support_instruction_sources import (
    _SupportInstructionSource,
    _SupportInstructionSources,
)
from ai_support.configuration_support_role_bindings import _SupportRoleBinding, _SupportRoleBindings
from ai_support.contracts import strict_json

_PREFIX = "configuration_support_skill_requirements_"
_JSON_BYTES = 1024 * 1024
_ROLES = 30
_CATALOG_ITEMS = 256
_TYPED_SKILLS = 500
_REQUIRED_SKILLS = 64
_DEPENDENCIES = 100
_REQUIRED_PROFILES = 100
_SELECTED_PROFILES = 30
_DEPENDENCY_DEPTH = 32
_CATALOG_PATHS = frozenset(
    {"agent-templates.json", "capabilities.json", "support-agent-skills/catalog.json"}
)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportRoleSkillRequirements:
    """One role's mandatory closure and requirements, never implicit grants."""

    role_id: str
    mandatory_skill_ids: tuple[str, ...]
    required_skill_ids: tuple[str, ...]
    required_tool_profile_ids: tuple[str, ...]
    selected_tool_profile_ids: tuple[str, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportSkillRequirements:
    """Joined structured declarations; typed artifacts and runtime remain unchecked."""

    roles: tuple[_SupportRoleSkillRequirements, ...]
    unchecked_core_role_ids: tuple[str, ...]
    registry_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _bytes(raw: object) -> None:
    if type(raw) is not bytes or not 0 < len(raw) <= _JSON_BYTES:
        raise ValueError(_PREFIX + "bytes")


def _snapshot_support_skill_registry(raw_registry: bytes, cancel_event: threading.Event) -> bytes:
    """Capture the same bounded immutable bytes before original-input composition."""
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
        raise ValueError(_PREFIX + "json") from None


def _identity(value: object) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(_PREFIX + "identity")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "identity") from None
    return value


def _identities(
    value: object, *, container: type, limit: int, cancel_event: threading.Event
) -> tuple[str, ...]:
    if type(value) is not container or not isinstance(value, (list, tuple)) or len(value) > limit:
        raise ValueError(_PREFIX + "identities")
    result = set()
    for item in value:
        _protected_key.check_cancelled(cancel_event)
        identity = _identity(item)
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_identity")
        result.add(identity)
    return tuple(sorted(result))


def _index(
    value: object, *, key: str, limit: int, cancel_event: threading.Event
) -> dict[str, dict]:
    if type(value) is not list or len(value) > limit:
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
    # Reuse the authenticated instruction owner's canonical path grammar only.
    try:
        return _instruction_path(value, skill_id=skill_id)
    except ValueError:
        raise ValueError(_PREFIX + "entrypoint") from None


def _selections(
    catalog_sources: _AgentCatalogSources,
    instruction_sources: _SupportInstructionSources,
    role_bindings: _SupportRoleBindings,
    cancel_event: threading.Event,
) -> tuple[tuple[str, ...], dict[str, tuple[str, ...]]]:
    core = _identities(
        catalog_sources.selected_core_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    support = _identities(
        catalog_sources.selected_support_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    instruction_support = _identities(
        instruction_sources.selected_support_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    unchecked_core = _identities(
        role_bindings.unchecked_core_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    if (
        set(core) & set(support)
        or len(core) + len(support) > _ROLES
        or core != unchecked_core
        or support != instruction_support
        or type(role_bindings.bindings) is not tuple
        or len(role_bindings.bindings) > _ROLES
    ):
        raise ValueError(_PREFIX + "selection")
    selections = {}
    for binding in role_bindings.bindings:
        _protected_key.check_cancelled(cancel_event)
        if type(binding) is not _SupportRoleBinding:
            raise ValueError(_PREFIX + "selection")
        role_id = _identity(binding.role_id)
        if role_id in selections:
            raise ValueError(_PREFIX + "duplicate_role")
        selections[role_id] = _identities(
            binding.selected_tool_profile_ids,
            container=tuple,
            limit=_SELECTED_PROFILES,
            cancel_event=cancel_event,
        )
    if set(support) != selections.keys():
        raise ValueError(_PREFIX + "selection")
    return core, selections


def _catalog_bytes(
    catalog_sources: _AgentCatalogSources, cancel_event: threading.Event
) -> dict[str, bytes]:
    if type(catalog_sources.sources) is not tuple or len(catalog_sources.sources) != 3:
        raise ValueError(_PREFIX + "catalogs")
    result = {}
    for source in catalog_sources.sources:
        _protected_key.check_cancelled(cancel_event)
        if (
            type(source) is not _AgentCatalogSource
            or type(source.source_path) is not str
            or source.source_path not in _CATALOG_PATHS
            or source.source_path in result
        ):
            raise ValueError(_PREFIX + "catalogs")
        _bytes(source.source_bytes)
        result[source.source_path] = source.source_bytes
    if result.keys() != _CATALOG_PATHS:
        raise ValueError(_PREFIX + "catalogs")
    return result


def _instruction_paths(
    instruction_sources: _SupportInstructionSources, cancel_event: threading.Event
) -> set[str]:
    if type(instruction_sources.sources) is not tuple or len(instruction_sources.sources) > 64:
        raise ValueError(_PREFIX + "instructions")
    paths = set()
    for source in instruction_sources.sources:
        _protected_key.check_cancelled(cancel_event)
        if type(source) is not _SupportInstructionSource:
            raise ValueError(_PREFIX + "instructions")
        path = _source_path(source.source_path)
        if path in paths:
            raise ValueError(_PREFIX + "duplicate_entrypoint")
        paths.add(path)
    return paths


def _source_skills(raw: bytes, cancel_event: threading.Event) -> dict[str, dict]:
    skills = _index(
        _object(raw).get("skills"),
        key="skill_id",
        limit=_CATALOG_ITEMS,
        cancel_event=cancel_event,
    )
    entrypoints = set()
    for identity, row in skills.items():
        _protected_key.check_cancelled(cancel_event)
        if row.get("content_kind") != "instruction_only":
            raise ValueError(_PREFIX + "content_kind")
        entrypoint = _source_path(row.get("entrypoint"), skill_id=identity)
        if entrypoint in entrypoints:
            raise ValueError(_PREFIX + "duplicate_entrypoint")
        entrypoints.add(entrypoint)
    return skills


def _closure(
    roots: tuple[str, ...], skills: dict[str, dict], cancel_event: threading.Event
) -> tuple[str, ...]:
    # Traversal state belongs to this role, never the aggregate instruction set.
    required: set[str] = set()
    visiting: set[str] = set()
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
        dependencies = _identities(
            skills[identity].get("depends_on_skill_ids"),
            container=list,
            limit=_DEPENDENCIES,
            cancel_event=cancel_event,
        )
        visiting.add(identity)
        height = 0
        for dependency in dependencies:
            _protected_key.check_cancelled(cancel_event)
            height = max(height, 1 + visit(dependency, depth + 1))
        visiting.remove(identity)
        heights[identity] = height
        return height

    for root in roots:
        visit(root, 0)
    _protected_key.check_cancelled(cancel_event)
    return tuple(sorted(required))


def _definition_requirements(
    identity: str,
    source: dict,
    definition: dict,
    instruction_paths: set[str],
    cancel_event: threading.Event,
) -> tuple[str, ...]:
    _protected_key.check_cancelled(cancel_event)
    if definition.get("content_kind") != "instruction_only":
        raise ValueError(_PREFIX + "content_kind")
    entrypoint = _source_path(definition.get("entrypoint"), skill_id=identity)
    if entrypoint != source["entrypoint"] or entrypoint not in instruction_paths:
        raise ValueError(_PREFIX + "entrypoint")
    dependencies = _identities(
        definition.get("depends_on_skill_ids"),
        container=list,
        limit=_DEPENDENCIES,
        cancel_event=cancel_event,
    )
    source_dependencies = _identities(
        source.get("depends_on_skill_ids"),
        container=list,
        limit=_DEPENDENCIES,
        cancel_event=cancel_event,
    )
    if dependencies != source_dependencies:
        raise ValueError(_PREFIX + "dependencies")
    return _identities(
        definition.get("required_tool_profile_ids"),
        container=list,
        limit=_REQUIRED_PROFILES,
        cancel_event=cancel_event,
    )


def _check_support_skill_requirements(
    *,
    raw_registry: bytes,
    references: ConfigurationReferences,
    catalog_sources: _AgentCatalogSources,
    instruction_sources: _SupportInstructionSources,
    role_bindings: _SupportRoleBindings,
    cancel_event: threading.Event,
) -> _SupportSkillRequirements:
    """Join signed structured requirements to retained content and actual selections.

    The original-input facade owns authentication. This private checker neither
    opens resources nor certifies typed artifact digests, files or version semantics.
    """
    _protected_key.check_cancelled(cancel_event)
    _bytes(raw_registry)
    if (
        type(references) is not ConfigurationReferences
        or type(catalog_sources) is not _AgentCatalogSources
        or type(instruction_sources) is not _SupportInstructionSources
        or type(role_bindings) is not _SupportRoleBindings
    ):
        raise ValueError(_PREFIX + "observations")
    registry_sha256 = hashlib.sha256(raw_registry).hexdigest()
    if (
        type(references.registry_sha256) is not str
        or references.registry_sha256 != registry_sha256
        or type(role_bindings.registry_sha256) is not str
        or role_bindings.registry_sha256 != registry_sha256
    ):
        raise ValueError(_PREFIX + "registry_digest")
    core, selections = _selections(
        catalog_sources, instruction_sources, role_bindings, cancel_event
    )
    if not selections:
        _protected_key.check_cancelled(cancel_event)
        return _SupportSkillRequirements((), core, registry_sha256)

    definitions = _index(
        _object(raw_registry).get("skills"),
        key="skill_id",
        limit=_TYPED_SKILLS,
        cancel_event=cancel_event,
    )
    catalogs = _catalog_bytes(catalog_sources, cancel_event)
    skills = _source_skills(catalogs["capabilities.json"], cancel_event)
    roles = _index(
        _object(catalogs["support-agent-skills/catalog.json"]).get("roles"),
        key="role_id",
        limit=_CATALOG_ITEMS,
        cancel_event=cancel_event,
    )
    instruction_paths = _instruction_paths(instruction_sources, cancel_event)
    instruction_skills = _identities(
        instruction_sources.required_skill_ids,
        container=tuple,
        limit=_REQUIRED_SKILLS,
        cancel_event=cancel_event,
    )
    aggregate: set[str] = set()
    observations = []
    for role_id in sorted(selections):
        _protected_key.check_cancelled(cancel_event)
        if role_id not in roles:
            raise ValueError(_PREFIX + "unknown_role")
        roots = _identities(
            roles[role_id].get("required_skills"),
            container=list,
            limit=_REQUIRED_SKILLS,
            cancel_event=cancel_event,
        )
        required = _closure(roots, skills, cancel_event)
        aggregate.update(required)
        if len(aggregate) > _REQUIRED_SKILLS:
            raise ValueError(_PREFIX + "required_limit")
        selected = selections[role_id]
        required_profiles: set[str] = set()
        for identity in required:
            _protected_key.check_cancelled(cancel_event)
            if identity not in definitions:
                raise ValueError(_PREFIX + "missing_definition")
            required_profiles.update(
                _definition_requirements(
                    identity,
                    skills[identity],
                    definitions[identity],
                    instruction_paths,
                    cancel_event,
                )
            )
            if not required_profiles <= set(selected):
                raise ValueError(_PREFIX + "tool_subset")
        observations.append(
            _SupportRoleSkillRequirements(
                role_id, roots, required, tuple(sorted(required_profiles)), selected
            )
        )
    if aggregate != set(instruction_skills):
        raise ValueError(_PREFIX + "instruction_selection")
    _protected_key.check_cancelled(cancel_event)
    return _SupportSkillRequirements(tuple(observations), core, registry_sha256)
