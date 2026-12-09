"""Private selected support-profile observations, without grants or admission."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from dataclasses import field as dataclass_field

from ai_support import _protected_key
from ai_support.configuration_agent_catalog_sources import _AgentCatalogSources
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_role_dependencies import (
    _RoleDependencyChecks,
    _RoleModelReference,
    _ToolArtifactReference,
    _ToolProfileBinding,
)
from ai_support.configuration_support_instruction_sources import _SupportInstructionSources
from ai_support.release_manifest import VerifiedManifest

_PREFIX = "configuration_support_role_bindings_"
_checks = _RoleDependencyChecks(_PREFIX)
_ROLES = 30
_REQUESTED_PROFILES = 30
_CEILING_PROFILES = 20
_CATALOG_ROLES = 256
_CATALOG_PATHS = frozenset(
    {"agent-templates.json", "capabilities.json", "support-agent-skills/catalog.json"}
)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportRoleBinding:
    """One selected role's declared subset; root-only remains a constraint."""

    role_id: str
    selected_tool_profile_ids: tuple[str, ...]
    declared_tool_profile_ceiling_ids: tuple[str, ...]
    root_only_tool_profile_ids: tuple[str, ...]
    resolved_tool_profiles: tuple[_ToolProfileBinding, ...]
    resolved_tool_ids: tuple[str, ...]
    selected_workspace: str
    declared_workspace_ceiling: str
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportRoleBindings:
    """Registry-joined observations, never current authority or compiled closure."""

    bindings: tuple[_SupportRoleBinding, ...]
    unchecked_core_role_ids: tuple[str, ...]
    registry_sha256: str
    tool_artifact_references: tuple[_ToolArtifactReference, ...]
    model_references: tuple[_RoleModelReference, ...]
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


def _snapshot_support_role_registry(raw_registry: bytes, cancel_event: threading.Event) -> bytes:
    """Retain bounded concrete immutable bytes before the original verifier."""
    _protected_key.check_cancelled(cancel_event)
    _checks.bytes(raw_registry)
    _protected_key.check_cancelled(cancel_event)
    return raw_registry


def _check_support_role_bindings(
    *,
    raw_registry: bytes,
    profile_bytes: bytes,
    references: ConfigurationReferences,
    manifest: VerifiedManifest,
    catalog_sources: _AgentCatalogSources,
    instruction_sources: _SupportInstructionSources,
    cancel_event: threading.Event,
) -> _SupportRoleBindings:
    """Check retained authenticated content without I/O or admission authority.

    Only the original-input facade supplies these private observations. The raw
    registry join precedes parsing; core roles retain no certified profile limit
    or ceiling. No skill dependency or instruction text can introduce a grant.
    Typed resolution binds declared IDs only, not routes, payloads or execution.
    """
    _protected_key.check_cancelled(cancel_event)
    _checks.bytes(raw_registry)
    if (
        type(references) is not ConfigurationReferences
        or type(catalog_sources) is not _AgentCatalogSources
        or type(instruction_sources) is not _SupportInstructionSources
    ):
        raise ValueError(_PREFIX + "observations")
    registry_sha256 = hashlib.sha256(raw_registry).hexdigest()
    if type(references.registry_sha256) is not str or references.registry_sha256 != registry_sha256:
        raise ValueError(_PREFIX + "registry_digest")
    _protected_key.check_cancelled(cancel_event)
    registry = _checks.object(raw_registry)
    roles = _checks.roles(registry.get("roles"), limit=_ROLES, cancel_event=cancel_event)
    core = _checks.identities(
        catalog_sources.selected_core_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    support = _checks.identities(
        catalog_sources.selected_support_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    instruction_support = _checks.identities(
        instruction_sources.selected_support_role_ids,
        container=tuple,
        limit=_ROLES,
        cancel_event=cancel_event,
    )
    if (
        set(core) & set(support)
        or set(core) | set(support) != roles.keys()
        or support != instruction_support
    ):
        raise ValueError(_PREFIX + "selection")
    if not support:
        _protected_key.check_cancelled(cancel_event)
        return _SupportRoleBindings((), core, registry_sha256, (), ())
    catalogs = _checks.catalog_bytes(catalog_sources, cancel_event, paths=_CATALOG_PATHS)
    inventory = _checks.inventory(catalogs["capabilities.json"], cancel_event)
    declared_roles = _checks.roles(
        _checks.object(catalogs["support-agent-skills/catalog.json"]).get("roles"),
        limit=_CATALOG_ROLES,
        cancel_event=cancel_event,
    )
    selections = []
    for role_id in support:
        _protected_key.check_cancelled(cancel_event)
        if role_id not in declared_roles:
            raise ValueError(_PREFIX + "unknown_role")
        ceiling = _checks.identities(
            declared_roles[role_id].get("tool_profiles"),
            container=list,
            limit=_CEILING_PROFILES,
            cancel_event=cancel_event,
        )
        for profile_id in ceiling:
            _protected_key.check_cancelled(cancel_event)
            if (
                profile_id not in inventory
                or inventory[profile_id]["consumer_class"] != "agent_role"
            ):
                raise ValueError(_PREFIX + "ceiling")
        selected = _checks.identities(
            roles[role_id].get("tool_profile_ids"),
            container=list,
            limit=_REQUESTED_PROFILES,
            cancel_event=cancel_event,
        )
        if not set(selected) <= set(ceiling):
            raise ValueError(_PREFIX + "subset")
        root_only = tuple(
            profile_id for profile_id in selected if inventory[profile_id]["root_only"]
        )
        selections.append((role_id, selected, ceiling, root_only))
    # Finish every ceiling/subset check before typed resolution.
    profiles = _checks.typed_profiles(registry.get("tool_profiles"), cancel_event)
    tools = _checks.typed_tools(registry.get("tools"), cancel_event)
    resolved: dict[str, _ToolProfileBinding] = {}
    resolved_selections = []
    for role_id, selected, ceiling, root_only in selections:
        _protected_key.check_cancelled(cancel_event)
        role_profiles = []
        role_tools: set[str] = set()
        for profile_id in selected:
            _protected_key.check_cancelled(cancel_event)
            if profile_id not in resolved:
                resolved[profile_id] = _checks.resolve_profile(
                    profile_id, profiles, tools, cancel_event
                )
            profile = resolved[profile_id]
            role_profiles.append(profile)
            for tool_id in profile.tool_ids:
                _protected_key.check_cancelled(cancel_event)
                role_tools.add(tool_id)
        resolved_selections.append(
            (role_id, selected, ceiling, root_only, tuple(role_profiles), tuple(sorted(role_tools)))
        )
    # Finish every role's typed checks before workspace narrowing.
    bindings = []
    for role_id, selected, ceiling, root_only, resolved_profiles, tool_ids in resolved_selections:
        _protected_key.check_cancelled(cancel_event)
        workspace = _checks.workspace(roles[role_id].get("workspace"))
        workspace_ceiling = _checks.workspace(declared_roles[role_id].get("workspace"))
        if workspace_ceiling == "read-only" and workspace != "read-only":
            raise ValueError(_PREFIX + "workspace_expansion")
        bindings.append(
            _SupportRoleBinding(
                role_id,
                selected,
                ceiling,
                root_only,
                resolved_profiles,
                tool_ids,
                workspace,
                workspace_ceiling,
            )
        )
    selected_tools: set[str] = set()
    for binding in bindings:
        _protected_key.check_cancelled(cancel_event)
        for tool_id in binding.resolved_tool_ids:
            _protected_key.check_cancelled(cancel_event)
            selected_tools.add(tool_id)
    artifact_references = _checks.tool_artifacts(
        tuple(sorted(selected_tools)), tools, manifest, references, cancel_event
    )
    model_references = _checks.role_model_references(
        support, roles, references.model_references, cancel_event
    )
    _checks.check_role_model_eligibility(profile_bytes, references, model_references, cancel_event)
    _protected_key.check_cancelled(cancel_event)
    return _SupportRoleBindings(
        tuple(bindings), core, registry_sha256, artifact_references, model_references
    )
