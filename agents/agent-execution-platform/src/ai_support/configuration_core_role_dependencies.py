"""Authenticated core-role dependencies, without instance ceilings or execution grants."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_agent_catalog_sources import _AgentCatalogSources
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_role_dependencies import (
    _RoleDependencyChecks,
    _RoleModelReference,
    _ToolArtifactReference,
    _ToolProfileBinding,
)
from ai_support.configuration_schema_content import (
    _check_schema_contents,
    _SchemaContents,
    _snapshot_schema_bytes,
)
from ai_support.release_manifest import VerifiedManifest

_PREFIX = "configuration_core_role_dependencies_"
_checks = _RoleDependencyChecks(_PREFIX)
_CORE_PATHS = frozenset({"agent-templates.json", "capabilities.json"})


@dataclass(frozen=True, slots=True, repr=False)
class _CoreRoleDependency:
    role_id: str
    selected_tool_profile_ids: tuple[str, ...]
    root_only_tool_profile_ids: tuple[str, ...]
    resolved_tool_profiles: tuple[_ToolProfileBinding, ...]
    resolved_tool_ids: tuple[str, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _CoreRoleDependencies:
    bindings: tuple[_CoreRoleDependency, ...]
    model_references: tuple[_RoleModelReference, ...]
    tool_artifact_references: tuple[_ToolArtifactReference, ...]
    schema_contents: _SchemaContents
    schema_references: tuple[_ToolArtifactReference, ...]
    unchecked_support_role_ids: tuple[str, ...]
    registry_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _snapshot_core_dependency_inputs(
    *, artifacts: dict[str, bytes], raw_registry: bytes, cancel_event: threading.Event
) -> tuple[dict[str, bytes], bytes]:
    """Capture only concrete bounded inputs before the original catalog verifier."""
    artifacts = _snapshot_schema_bytes(artifacts, cancel_event, prefix=_PREFIX)
    _checks.bytes(raw_registry)
    _protected_key.check_cancelled(cancel_event)
    return artifacts, raw_registry


def _check_core_role_dependencies(
    *,
    artifacts: dict[str, bytes],
    raw_registry: bytes,
    profile_bytes: bytes,
    references: ConfigurationReferences,
    manifest: VerifiedManifest,
    catalog_sources: _AgentCatalogSources,
    cancel_event: threading.Event,
) -> _CoreRoleDependencies:
    """The original-input facade owns authentication; this stage performs no I/O."""
    artifacts, raw_registry = _snapshot_core_dependency_inputs(
        artifacts=artifacts, raw_registry=raw_registry, cancel_event=cancel_event
    )
    if (
        type(references) is not ConfigurationReferences
        or type(catalog_sources) is not _AgentCatalogSources
    ):
        raise ValueError(_PREFIX + "observations")
    registry_sha256 = hashlib.sha256(raw_registry).hexdigest()
    if type(references.registry_sha256) is not str or references.registry_sha256 != registry_sha256:
        raise ValueError(_PREFIX + "registry_digest")
    _protected_key.check_cancelled(cancel_event)
    registry = _checks.object(raw_registry)
    roles = _checks.roles(registry.get("roles"), limit=30, cancel_event=cancel_event)
    core = _checks.identities(
        catalog_sources.selected_core_role_ids, container=tuple, limit=30, cancel_event=cancel_event
    )
    support = _checks.identities(
        catalog_sources.selected_support_role_ids,
        container=tuple,
        limit=30,
        cancel_event=cancel_event,
    )
    if set(core) & set(support) or set(core) | set(support) != roles.keys():
        raise ValueError(_PREFIX + "selection")
    if not core:
        content = _check_schema_contents(
            artifacts=artifacts, digests={}, cancel_event=cancel_event, prefix=_PREFIX
        )
        _protected_key.check_cancelled(cancel_event)
        return _CoreRoleDependencies((), (), (), content, (), support, registry_sha256)

    paths = _CORE_PATHS | ({"support-agent-skills/catalog.json"} if support else set())
    catalogs = _checks.catalog_bytes(catalog_sources, cancel_event, paths=paths)
    inventory = _checks.inventory(catalogs["capabilities.json"], cancel_event)
    selections = []
    for role_id in core:
        _protected_key.check_cancelled(cancel_event)
        selected = _checks.identities(
            roles[role_id].get("tool_profile_ids"),
            container=list,
            limit=30,
            cancel_event=cancel_event,
        )
        for identity in selected:
            _protected_key.check_cancelled(cancel_event)
            if identity not in inventory:
                raise ValueError(_PREFIX + "unknown_profile")
            if inventory[identity]["consumer_class"] != "agent_role":
                raise ValueError(_PREFIX + "profile_consumer")
        root_only = tuple(identity for identity in selected if inventory[identity]["root_only"])
        selections.append((role_id, selected, root_only))

    profiles = _checks.typed_profiles(registry.get("tool_profiles"), cancel_event)
    tools = _checks.typed_tools(registry.get("tools"), cancel_event)
    resolved: dict[str, _ToolProfileBinding] = {}
    bindings = []
    all_tools: set[str] = set()
    for role_id, selected, root_only in selections:
        _protected_key.check_cancelled(cancel_event)
        role_profiles = []
        role_tools: set[str] = set()
        for identity in selected:
            _protected_key.check_cancelled(cancel_event)
            if identity not in resolved:
                resolved[identity] = _checks.resolve_profile(
                    identity, profiles, tools, cancel_event
                )
            profile = resolved[identity]
            role_profiles.append(profile)
            for tool_id in profile.tool_ids:
                _protected_key.check_cancelled(cancel_event)
                role_tools.add(tool_id)
        all_tools.update(role_tools)
        bindings.append(
            _CoreRoleDependency(
                role_id, selected, root_only, tuple(role_profiles), tuple(sorted(role_tools))
            )
        )

    selected_tools = tuple(sorted(all_tools))
    tool_references = _checks.tool_artifacts(
        selected_tools, tools, manifest, references, cancel_event
    )
    models = _checks.role_model_references(core, roles, references.model_references, cancel_event)
    _checks.check_role_model_eligibility(profile_bytes, references, models, cancel_event)
    digests, schema_references = _checks.tool_schema_references(
        selected_tools, tool_references, cancel_event
    )
    content = _check_schema_contents(
        artifacts=artifacts, digests=digests, cancel_event=cancel_event, prefix=_PREFIX
    )
    _protected_key.check_cancelled(cancel_event)
    return _CoreRoleDependencies(
        tuple(bindings),
        models,
        tool_references,
        content,
        schema_references,
        support,
        registry_sha256,
    )
