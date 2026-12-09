"""Private selected support-profile observations, without grants or admission."""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass
from dataclasses import field as dataclass_field

from ai_support import _protected_key
from ai_support.configuration import _tool_definition_identities
from ai_support.configuration_agent_catalog_sources import _AgentCatalogSource, _AgentCatalogSources
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_support_instruction_sources import _SupportInstructionSources
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

_PREFIX = "configuration_support_role_bindings_"
_JSON_BYTES = 1024 * 1024
_ROLES = 30
_REQUESTED_PROFILES = 30
_CEILING_PROFILES = 20
_INVENTORY_PROFILES = 100
_CATALOG_ROLES = 256
_TYPED_PROFILES = 500
_TOOLS = 500
_PROFILE_TOOLS = 100
_ARTIFACTS = 200
_MODEL_PROFILES = 30
_ARTIFACT_KINDS = frozenset(
    {"image", "chart", "wheel", "skill_bundle", "policy", "schema", "tool", "dataset", "codec"}
)
_DIGEST_KINDS = frozenset({"oci_manifest", "blob"})
_CATALOG_PATHS = frozenset(
    {"agent-templates.json", "capabilities.json", "support-agent-skills/catalog.json"}
)
_PROFILE_FIELDS = frozenset({"profile_id", "resolution", "root_only", "consumer_class"})


@dataclass(frozen=True, slots=True, repr=False)
class _SupportToolProfileBinding:
    """Exact declared tool IDs for one selected profile, not tool availability."""

    profile_id: str
    tool_ids: tuple[str, ...]
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportRoleBinding:
    """One selected role's declared subset; root-only remains a constraint."""

    role_id: str
    selected_tool_profile_ids: tuple[str, ...]
    declared_tool_profile_ceiling_ids: tuple[str, ...]
    root_only_tool_profile_ids: tuple[str, ...]
    resolved_tool_profiles: tuple[_SupportToolProfileBinding, ...]
    resolved_tool_ids: tuple[str, ...]
    selected_workspace: str
    declared_workspace_ceiling: str
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportToolArtifactReference:
    """One exact release declaration, not artifact payload or runtime validation."""

    tool_id: str
    field: str
    artifact_id: str
    digest: str
    kind: str
    digest_kind: str
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportRoleModelReference:
    """One role's authenticated model declaration, not permission or availability."""

    role_id: str
    model_profile_id: str
    wire_contract_id: str
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportRoleBindings:
    """Registry-joined observations, never current authority or compiled closure."""

    bindings: tuple[_SupportRoleBinding, ...]
    unchecked_core_role_ids: tuple[str, ...]
    registry_sha256: str
    tool_artifact_references: tuple[_SupportToolArtifactReference, ...]
    model_references: tuple[_SupportRoleModelReference, ...]
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


def _bytes(raw: object) -> None:
    if type(raw) is not bytes or not 0 < len(raw) <= _JSON_BYTES:
        raise ValueError(_PREFIX + "bytes")


def _snapshot_support_role_registry(raw_registry: bytes, cancel_event: threading.Event) -> bytes:
    """Retain bounded concrete immutable bytes before the original verifier."""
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
    if not isinstance(value, (list, tuple)) or type(value) is not container or len(value) > limit:
        raise ValueError(_PREFIX + "identities")
    result = set()
    for item in value:
        _protected_key.check_cancelled(cancel_event)
        identity = _identity(item)
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_identity")
        result.add(identity)
    return tuple(sorted(result))


def _roles(value: object, *, limit: int, cancel_event: threading.Event) -> dict[str, dict]:
    if type(value) is not list or len(value) > limit:
        raise ValueError(_PREFIX + "roles")
    result = {}
    for row in value:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "roles")
        identity = _identity(row.get("role_id"))
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_role")
        result[identity] = row
    return result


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


def _inventory(raw: bytes, cancel_event: threading.Event) -> dict[str, dict]:
    rows = _object(raw).get("tool_profiles")
    if type(rows) is not list or not 1 <= len(rows) <= _INVENTORY_PROFILES:
        raise ValueError(_PREFIX + "inventory")
    result = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if (
            type(row) is not dict
            or row.keys() != _PROFILE_FIELDS
            or type(row["resolution"]) is not str
            or row["resolution"] != "exact-reviewed-release-definitions"
            or type(row["root_only"]) is not bool
            or type(row["consumer_class"]) is not str
            or row["consumer_class"] not in ("agent_role", "external_contributor")
        ):
            raise ValueError(_PREFIX + "inventory")
        identity = _identity(row["profile_id"])
        if identity in result:
            raise ValueError(_PREFIX + "duplicate_profile")
        result[identity] = row
    return result


def _typed_profiles(value: object, cancel_event: threading.Event) -> dict[str, dict]:
    if type(value) is not list or len(value) > _TYPED_PROFILES:
        raise ValueError(_PREFIX + "typed_profiles")
    profiles = {}
    for row in value:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "typed_profiles")
        identity = _identity(row.get("profile_id"))
        if identity in profiles:
            raise ValueError(_PREFIX + "duplicate_typed_profile")
        profiles[identity] = row
    return profiles


def _typed_tools(value: object, cancel_event: threading.Event) -> dict[str, dict]:
    if type(value) is not list or len(value) > _TOOLS:
        raise ValueError(_PREFIX + "tools")
    for row in value:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict or not {"tool_id", "kind", "server_id", "name"} <= row.keys():
            raise ValueError(_PREFIX + "tools")
        _identity(row["tool_id"])
        kind = row["kind"]
        if type(kind) is not str or kind not in {"mcp", "domain", "runtime"}:
            raise ValueError(_PREFIX + "tool_kind")
        if kind == "mcp":
            _identity(row["server_id"])
        elif row["server_id"] is not None:
            raise ValueError(_PREFIX + "tool_server")
        name = row["name"]
        if (
            type(name) is not str
            or not 1 <= len(name) <= 128
            or re.fullmatch(r"[A-Za-z0-9_.-]+", name) is None
        ):
            raise ValueError(_PREFIX + "tool_name")
    _protected_key.check_cancelled(cancel_event)
    try:
        tools = _tool_definition_identities(value)
    except (KeyError, TypeError, ValueError):
        raise ValueError(_PREFIX + "tool_identity") from None
    finally:
        _protected_key.check_cancelled(cancel_event)
    return tools


def _resolve_profile(
    profile_id: str,
    profiles: dict[str, dict],
    tools: dict[str, dict],
    cancel_event: threading.Event,
) -> _SupportToolProfileBinding:
    if profile_id not in profiles:
        raise ValueError(_PREFIX + "unknown_typed_profile")
    tool_ids = _identities(
        profiles[profile_id].get("tool_ids"),
        container=list,
        limit=_PROFILE_TOOLS,
        cancel_event=cancel_event,
    )
    if not tool_ids:
        raise ValueError(_PREFIX + "profile_tools")
    for tool_id in tool_ids:
        _protected_key.check_cancelled(cancel_event)
        if tool_id not in tools:
            raise ValueError(_PREFIX + "unknown_tool")
    return _SupportToolProfileBinding(profile_id, tool_ids)


def _workspace(value: object) -> str:
    if type(value) is not str or value not in ("read-only", "isolated-write"):
        raise ValueError(_PREFIX + "workspace")
    return value


def _declared_digest(value: object) -> str:
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ValueError(_PREFIX + "artifact_digest")
    return value


def _tool_artifacts(
    tool_ids: tuple[str, ...],
    tools: dict[str, dict],
    manifest: VerifiedManifest,
    references: ConfigurationReferences,
    cancel_event: threading.Event,
) -> tuple[_SupportToolArtifactReference, ...]:
    _protected_key.check_cancelled(cancel_event)
    if not tool_ids:
        return ()
    if type(manifest) is not VerifiedManifest:
        raise ValueError(_PREFIX + "manifest")
    _bytes(manifest.manifest_bytes)
    manifest_sha256 = hashlib.sha256(manifest.manifest_bytes).hexdigest()
    if (
        type(manifest.manifest_sha256) is not str
        or manifest.manifest_sha256 != manifest_sha256
        or type(references.manifest_sha256) is not str
        or references.manifest_sha256 != manifest_sha256
    ):
        raise ValueError(_PREFIX + "manifest_digest")
    _protected_key.check_cancelled(cancel_event)
    rows = _object(manifest.manifest_bytes).get("artifacts")
    if type(rows) is not list or not 1 <= len(rows) <= _ARTIFACTS:
        raise ValueError(_PREFIX + "artifacts")
    artifacts = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "artifacts")
        artifact_id = _identity(row.get("artifact_id"))
        if artifact_id in artifacts:
            raise ValueError(_PREFIX + "duplicate_artifact")
        artifacts[artifact_id] = row
    carrier_id = _identity(references.registry_artifact_id)
    observations = []
    for tool_id in tool_ids:
        _protected_key.check_cancelled(cancel_event)
        tool = tools[tool_id]
        for name in ("input_schema", "model_metadata", "output_schema"):
            _protected_key.check_cancelled(cancel_event)
            artifact_id = _identity(tool.get(name + "_artifact_id"))
            digest = _declared_digest(tool.get(name + "_digest"))
            artifact = artifacts.get(artifact_id)
            if artifact is None or _declared_digest(artifact.get("digest")) != digest:
                raise ValueError(_PREFIX + "artifact")
            kind, digest_kind = artifact.get("kind"), artifact.get("digest_kind")
            if (
                type(kind) is not str
                or kind not in _ARTIFACT_KINDS
                or type(digest_kind) is not str
                or digest_kind not in _DIGEST_KINDS
                or (name != "model_metadata" and (kind != "schema" or digest_kind != "blob"))
                or (name == "model_metadata" and artifact_id == carrier_id)
            ):
                raise ValueError(_PREFIX + "artifact")
            observations.append(
                _SupportToolArtifactReference(tool_id, name, artifact_id, digest, kind, digest_kind)
            )
    _protected_key.check_cancelled(cancel_event)
    return tuple(observations)


def _role_model_references(
    support: tuple[str, ...],
    roles: dict[str, dict],
    mapping: object,
    cancel_event: threading.Event,
) -> tuple[_SupportRoleModelReference, ...]:
    _protected_key.check_cancelled(cancel_event)
    if type(mapping) is not tuple or len(mapping) > _MODEL_PROFILES:
        raise ValueError(_PREFIX + "model_references")
    models: dict[str, str] = {}
    for row in mapping:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not tuple or len(row) != 2:
            raise ValueError(_PREFIX + "model_references")
        try:
            model_id = _identity(row[0])
            wire_id = _identity(row[1])
        except ValueError:
            raise ValueError(_PREFIX + "model_references") from None
        _protected_key.check_cancelled(cancel_event)
        if model_id in models:
            raise ValueError(_PREFIX + "model_references")
        models[model_id] = wire_id
    observations = []
    for role_id in support:
        _protected_key.check_cancelled(cancel_event)
        model_id = _identity(roles[role_id].get("model_profile_id"))
        if model_id not in models:
            raise ValueError(_PREFIX + "model_reference")
        observations.append(_SupportRoleModelReference(role_id, model_id, models[model_id]))
    _protected_key.check_cancelled(cancel_event)
    return tuple(observations)


def _check_role_model_eligibility(
    profile_bytes: bytes,
    references: ConfigurationReferences,
    model_references: tuple[_SupportRoleModelReference, ...],
    cancel_event: threading.Event,
) -> None:
    """Check exact declared role eligibility, without current grants or admission."""
    _protected_key.check_cancelled(cancel_event)
    if type(profile_bytes) is not bytes or not 0 < len(profile_bytes) <= _JSON_BYTES:
        raise ValueError(_PREFIX + "profile_bytes")
    profile_sha256 = hashlib.sha256(profile_bytes).hexdigest()
    _protected_key.check_cancelled(cancel_event)
    if type(references.profile_sha256) is not str or references.profile_sha256 != profile_sha256:
        raise ValueError(_PREFIX + "profile_digest")
    _protected_key.check_cancelled(cancel_event)
    try:
        profile = strict_json(profile_bytes)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError(_PREFIX + "model_profiles") from None
    _protected_key.check_cancelled(cancel_event)
    if type(profile) is not dict:
        raise ValueError(_PREFIX + "model_profiles")
    spec = profile.get("spec")
    if type(spec) is not dict:
        raise ValueError(_PREFIX + "model_profiles")
    rows = spec.get("model_profiles")
    if type(rows) is not list or len(rows) > _MODEL_PROFILES:
        raise ValueError(_PREFIX + "model_profiles")
    models: dict[str, dict] = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not dict:
            raise ValueError(_PREFIX + "model_profiles")
        try:
            model_id = _identity(row.get("profile_id"))
        except ValueError:
            raise ValueError(_PREFIX + "model_profiles") from None
        if model_id in models:
            raise ValueError(_PREFIX + "model_profiles")
        models[model_id] = row

    selected_models: set[str] = set()
    for reference in model_references:
        _protected_key.check_cancelled(cancel_event)
        selected_models.add(reference.model_profile_id)
    selected = sorted(selected_models)
    for model_id in selected:
        _protected_key.check_cancelled(cancel_event)
        if model_id not in models:
            raise ValueError(_PREFIX + "model_profile")

    allowed_roles: dict[str, set[str]] = {}
    for model_id in selected:
        _protected_key.check_cancelled(cancel_event)
        role_ids = models[model_id].get("role_ids")
        if type(role_ids) is not list or len(role_ids) > _ROLES:
            raise ValueError(_PREFIX + "model_profiles")
        eligible: set[str] = set()
        for role_id in role_ids:
            _protected_key.check_cancelled(cancel_event)
            try:
                eligible.add(_identity(role_id))
            except ValueError:
                raise ValueError(_PREFIX + "model_profiles") from None
        allowed_roles[model_id] = eligible
    for reference in model_references:
        _protected_key.check_cancelled(cancel_event)
        if reference.role_id not in allowed_roles[reference.model_profile_id]:
            raise ValueError(_PREFIX + "model_eligibility")
    _protected_key.check_cancelled(cancel_event)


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
    _bytes(raw_registry)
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
    registry = _object(raw_registry)
    roles = _roles(registry.get("roles"), limit=_ROLES, cancel_event=cancel_event)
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
    if (
        set(core) & set(support)
        or set(core) | set(support) != roles.keys()
        or support != instruction_support
    ):
        raise ValueError(_PREFIX + "selection")
    if not support:
        _protected_key.check_cancelled(cancel_event)
        return _SupportRoleBindings((), core, registry_sha256, (), ())

    catalogs = _catalog_bytes(catalog_sources, cancel_event)
    inventory = _inventory(catalogs["capabilities.json"], cancel_event)
    declared_roles = _roles(
        _object(catalogs["support-agent-skills/catalog.json"]).get("roles"),
        limit=_CATALOG_ROLES,
        cancel_event=cancel_event,
    )
    selections = []
    for role_id in support:
        _protected_key.check_cancelled(cancel_event)
        if role_id not in declared_roles:
            raise ValueError(_PREFIX + "unknown_role")
        ceiling = _identities(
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
        selected = _identities(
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

    # Complete every earlier role/ceiling/subset check before typed resolution.
    profiles = _typed_profiles(registry.get("tool_profiles"), cancel_event)
    tools = _typed_tools(registry.get("tools"), cancel_event)
    resolved: dict[str, _SupportToolProfileBinding] = {}
    resolved_selections = []
    for role_id, selected, ceiling, root_only in selections:
        _protected_key.check_cancelled(cancel_event)
        role_profiles = []
        role_tools: set[str] = set()
        for profile_id in selected:
            _protected_key.check_cancelled(cancel_event)
            if profile_id not in resolved:
                resolved[profile_id] = _resolve_profile(profile_id, profiles, tools, cancel_event)
            profile = resolved[profile_id]
            role_profiles.append(profile)
            for tool_id in profile.tool_ids:
                _protected_key.check_cancelled(cancel_event)
                role_tools.add(tool_id)
        resolved_selections.append(
            (
                role_id,
                selected,
                ceiling,
                root_only,
                tuple(role_profiles),
                tuple(sorted(role_tools)),
            )
        )

    # Complete every role's typed checks before inspecting workspace narrowing.
    bindings = []
    for role_id, selected, ceiling, root_only, resolved_profiles, tool_ids in resolved_selections:
        _protected_key.check_cancelled(cancel_event)
        workspace = _workspace(roles[role_id].get("workspace"))
        workspace_ceiling = _workspace(declared_roles[role_id].get("workspace"))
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
    artifact_references = _tool_artifacts(
        tuple(sorted(selected_tools)), tools, manifest, references, cancel_event
    )
    model_references = _role_model_references(
        support, roles, references.model_references, cancel_event
    )
    _check_role_model_eligibility(profile_bytes, references, model_references, cancel_event)
    _protected_key.check_cancelled(cancel_event)
    return _SupportRoleBindings(
        tuple(bindings), core, registry_sha256, artifact_references, model_references
    )
