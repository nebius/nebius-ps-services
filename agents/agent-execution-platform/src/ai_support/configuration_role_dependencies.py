"""Canonical bounded role dependencies; callers retain selection and authority ownership."""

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
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

_JSON_BYTES = 1024 * 1024
_ROLES = 30
_INVENTORY_PROFILES = 100
_TYPED_PROFILES = 500
_TOOLS = 500
_PROFILE_TOOLS = 100
_ARTIFACTS = 200
_MODEL_PROFILES = 30
_ARTIFACT_KINDS = frozenset(
    {"image", "chart", "wheel", "skill_bundle", "policy", "schema", "tool", "dataset", "codec"}
)
_DIGEST_KINDS = frozenset({"oci_manifest", "blob"})
_PROFILE_FIELDS = frozenset({"profile_id", "resolution", "root_only", "consumer_class"})
_REFERENCES = 1500


@dataclass(frozen=True, slots=True, repr=False)
class _ToolProfileBinding:
    """Exact declared tool IDs for one selected profile, not tool availability."""

    profile_id: str
    tool_ids: tuple[str, ...]
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _ToolArtifactReference:
    """One exact release declaration, not artifact payload or runtime validation."""

    tool_id: str
    field: str
    artifact_id: str
    digest: str
    kind: str
    digest_kind: str
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _RoleModelReference:
    """One role's authenticated model declaration, not permission or availability."""

    role_id: str
    model_profile_id: str
    wire_contract_id: str
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


class _RoleDependencyChecks:
    """Stage checks explicitly; the caller fixes its diagnostic prefix."""

    def __init__(self, prefix: str):
        self._prefix = prefix

    def bytes(self, raw: object) -> None:
        if type(raw) is not bytes or not 0 < len(raw) <= _JSON_BYTES:
            raise ValueError(self._prefix + "bytes")

    def object(self, raw: bytes) -> dict:
        self.bytes(raw)
        try:
            value = strict_json(raw)
            if type(value) is not dict:
                raise ValueError
            return value
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise ValueError(self._prefix + "json") from None

    def identity(self, value: object) -> str:
        if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
            raise ValueError(self._prefix + "identity")
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeError:
            raise ValueError(self._prefix + "identity") from None
        return value

    def identities(
        self, value: object, *, container: type, limit: int, cancel_event: threading.Event
    ) -> tuple[str, ...]:
        if (
            not isinstance(value, (list, tuple))
            or type(value) is not container
            or len(value) > limit
        ):
            raise ValueError(self._prefix + "identities")
        result = set()
        for item in value:
            _protected_key.check_cancelled(cancel_event)
            identity = self.identity(item)
            if identity in result:
                raise ValueError(self._prefix + "duplicate_identity")
            result.add(identity)
        return tuple(sorted(result))

    def roles(self, value: object, *, limit: int, cancel_event: threading.Event) -> dict[str, dict]:
        if type(value) is not list or len(value) > limit:
            raise ValueError(self._prefix + "roles")
        result = {}
        for row in value:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not dict:
                raise ValueError(self._prefix + "roles")
            identity = self.identity(row.get("role_id"))
            if identity in result:
                raise ValueError(self._prefix + "duplicate_role")
            result[identity] = row
        return result

    def catalog_bytes(
        self,
        catalog_sources: _AgentCatalogSources,
        cancel_event: threading.Event,
        *,
        paths: frozenset,
    ) -> dict[str, bytes]:
        if type(catalog_sources.sources) is not tuple or len(catalog_sources.sources) != len(paths):
            raise ValueError(self._prefix + "catalogs")
        result = {}
        for source in catalog_sources.sources:
            _protected_key.check_cancelled(cancel_event)
            if (
                type(source) is not _AgentCatalogSource
                or type(source.source_path) is not str
                or source.source_path not in paths
                or (source.source_path in result)
            ):
                raise ValueError(self._prefix + "catalogs")
            self.bytes(source.source_bytes)
            result[source.source_path] = source.source_bytes
        if result.keys() != paths:
            raise ValueError(self._prefix + "catalogs")
        return result

    def inventory(self, raw: bytes, cancel_event: threading.Event) -> dict[str, dict]:
        rows = self.object(raw).get("tool_profiles")
        if type(rows) is not list or not 1 <= len(rows) <= _INVENTORY_PROFILES:
            raise ValueError(self._prefix + "inventory")
        result = {}
        for row in rows:
            _protected_key.check_cancelled(cancel_event)
            if (
                type(row) is not dict
                or row.keys() != _PROFILE_FIELDS
                or type(row["resolution"]) is not str
                or (row["resolution"] != "exact-reviewed-release-definitions")
                or (type(row["root_only"]) is not bool)
                or (type(row["consumer_class"]) is not str)
                or (row["consumer_class"] not in ("agent_role", "external_contributor"))
            ):
                raise ValueError(self._prefix + "inventory")
            identity = self.identity(row["profile_id"])
            if identity in result:
                raise ValueError(self._prefix + "duplicate_profile")
            result[identity] = row
        return result

    def typed_profiles(self, value: object, cancel_event: threading.Event) -> dict[str, dict]:
        if type(value) is not list or len(value) > _TYPED_PROFILES:
            raise ValueError(self._prefix + "typed_profiles")
        profiles = {}
        for row in value:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not dict:
                raise ValueError(self._prefix + "typed_profiles")
            identity = self.identity(row.get("profile_id"))
            if identity in profiles:
                raise ValueError(self._prefix + "duplicate_typed_profile")
            profiles[identity] = row
        return profiles

    def typed_tools(self, value: object, cancel_event: threading.Event) -> dict[str, dict]:
        if type(value) is not list or len(value) > _TOOLS:
            raise ValueError(self._prefix + "tools")
        for row in value:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not dict or not {"tool_id", "kind", "server_id", "name"} <= row.keys():
                raise ValueError(self._prefix + "tools")
            self.identity(row["tool_id"])
            kind = row["kind"]
            if type(kind) is not str or kind not in {"mcp", "domain", "runtime"}:
                raise ValueError(self._prefix + "tool_kind")
            if kind == "mcp":
                self.identity(row["server_id"])
            elif row["server_id"] is not None:
                raise ValueError(self._prefix + "tool_server")
            name = row["name"]
            if (
                type(name) is not str
                or not 1 <= len(name) <= 128
                or re.fullmatch("[A-Za-z0-9_.-]+", name) is None
            ):
                raise ValueError(self._prefix + "tool_name")
        _protected_key.check_cancelled(cancel_event)
        try:
            tools = _tool_definition_identities(value)
        except (KeyError, TypeError, ValueError):
            raise ValueError(self._prefix + "tool_identity") from None
        finally:
            _protected_key.check_cancelled(cancel_event)
        return tools

    def resolve_profile(
        self,
        profile_id: str,
        profiles: dict[str, dict],
        tools: dict[str, dict],
        cancel_event: threading.Event,
    ) -> _ToolProfileBinding:
        if profile_id not in profiles:
            raise ValueError(self._prefix + "unknown_typed_profile")
        tool_ids = self.identities(
            profiles[profile_id].get("tool_ids"),
            container=list,
            limit=_PROFILE_TOOLS,
            cancel_event=cancel_event,
        )
        if not tool_ids:
            raise ValueError(self._prefix + "profile_tools")
        for tool_id in tool_ids:
            _protected_key.check_cancelled(cancel_event)
            if tool_id not in tools:
                raise ValueError(self._prefix + "unknown_tool")
        return _ToolProfileBinding(profile_id, tool_ids)

    def workspace(self, value: object) -> str:
        if type(value) is not str or value not in ("read-only", "isolated-write"):
            raise ValueError(self._prefix + "workspace")
        return value

    def declared_digest(self, value: object) -> str:
        if type(value) is not str or re.fullmatch("[a-f0-9]{64}", value) is None:
            raise ValueError(self._prefix + "artifact_digest")
        return value

    def tool_artifacts(
        self,
        tool_ids: tuple[str, ...],
        tools: dict[str, dict],
        manifest: VerifiedManifest,
        references: ConfigurationReferences,
        cancel_event: threading.Event,
    ) -> tuple[_ToolArtifactReference, ...]:
        _protected_key.check_cancelled(cancel_event)
        if not tool_ids:
            return ()
        if type(manifest) is not VerifiedManifest:
            raise ValueError(self._prefix + "manifest")
        self.bytes(manifest.manifest_bytes)
        manifest_sha256 = hashlib.sha256(manifest.manifest_bytes).hexdigest()
        if (
            type(manifest.manifest_sha256) is not str
            or manifest.manifest_sha256 != manifest_sha256
            or type(references.manifest_sha256) is not str
            or (references.manifest_sha256 != manifest_sha256)
        ):
            raise ValueError(self._prefix + "manifest_digest")
        _protected_key.check_cancelled(cancel_event)
        rows = self.object(manifest.manifest_bytes).get("artifacts")
        if type(rows) is not list or not 1 <= len(rows) <= _ARTIFACTS:
            raise ValueError(self._prefix + "artifacts")
        artifacts = {}
        for row in rows:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not dict:
                raise ValueError(self._prefix + "artifacts")
            artifact_id = self.identity(row.get("artifact_id"))
            if artifact_id in artifacts:
                raise ValueError(self._prefix + "duplicate_artifact")
            artifacts[artifact_id] = row
        carrier_id = self.identity(references.registry_artifact_id)
        observations = []
        for tool_id in tool_ids:
            _protected_key.check_cancelled(cancel_event)
            tool = tools[tool_id]
            for name in ("input_schema", "model_metadata", "output_schema"):
                _protected_key.check_cancelled(cancel_event)
                artifact_id = self.identity(tool.get(name + "_artifact_id"))
                digest = self.declared_digest(tool.get(name + "_digest"))
                artifact = artifacts.get(artifact_id)
                if artifact is None or self.declared_digest(artifact.get("digest")) != digest:
                    raise ValueError(self._prefix + "artifact")
                kind, digest_kind = (artifact.get("kind"), artifact.get("digest_kind"))
                if (
                    type(kind) is not str
                    or kind not in _ARTIFACT_KINDS
                    or type(digest_kind) is not str
                    or (digest_kind not in _DIGEST_KINDS)
                    or (name != "model_metadata" and (kind != "schema" or digest_kind != "blob"))
                    or (name == "model_metadata" and artifact_id == carrier_id)
                ):
                    raise ValueError(self._prefix + "artifact")
                observations.append(
                    _ToolArtifactReference(tool_id, name, artifact_id, digest, kind, digest_kind)
                )
        _protected_key.check_cancelled(cancel_event)
        return tuple(observations)

    def role_model_references(
        self,
        selected_role_ids: tuple[str, ...],
        roles: dict[str, dict],
        mapping: object,
        cancel_event: threading.Event,
    ) -> tuple[_RoleModelReference, ...]:
        _protected_key.check_cancelled(cancel_event)
        if type(mapping) is not tuple or len(mapping) > _MODEL_PROFILES:
            raise ValueError(self._prefix + "model_references")
        models: dict[str, str] = {}
        for row in mapping:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not tuple or len(row) != 2:
                raise ValueError(self._prefix + "model_references")
            try:
                model_id = self.identity(row[0])
                wire_id = self.identity(row[1])
            except ValueError:
                raise ValueError(self._prefix + "model_references") from None
            _protected_key.check_cancelled(cancel_event)
            if model_id in models:
                raise ValueError(self._prefix + "model_references")
            models[model_id] = wire_id
        observations = []
        for role_id in selected_role_ids:
            _protected_key.check_cancelled(cancel_event)
            model_id = self.identity(roles[role_id].get("model_profile_id"))
            if model_id not in models:
                raise ValueError(self._prefix + "model_reference")
            observations.append(_RoleModelReference(role_id, model_id, models[model_id]))
        _protected_key.check_cancelled(cancel_event)
        return tuple(observations)

    def check_role_model_eligibility(
        self,
        profile_bytes: bytes,
        references: ConfigurationReferences,
        model_references: tuple[_RoleModelReference, ...],
        cancel_event: threading.Event,
    ) -> None:
        """Check exact declared role eligibility, without current grants or admission."""
        _protected_key.check_cancelled(cancel_event)
        if type(profile_bytes) is not bytes or not 0 < len(profile_bytes) <= _JSON_BYTES:
            raise ValueError(self._prefix + "profile_bytes")
        profile_sha256 = hashlib.sha256(profile_bytes).hexdigest()
        _protected_key.check_cancelled(cancel_event)
        if (
            type(references.profile_sha256) is not str
            or references.profile_sha256 != profile_sha256
        ):
            raise ValueError(self._prefix + "profile_digest")
        _protected_key.check_cancelled(cancel_event)
        try:
            profile = strict_json(profile_bytes)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise ValueError(self._prefix + "model_profiles") from None
        _protected_key.check_cancelled(cancel_event)
        if type(profile) is not dict:
            raise ValueError(self._prefix + "model_profiles")
        spec = profile.get("spec")
        if type(spec) is not dict:
            raise ValueError(self._prefix + "model_profiles")
        rows = spec.get("model_profiles")
        if type(rows) is not list or len(rows) > _MODEL_PROFILES:
            raise ValueError(self._prefix + "model_profiles")
        models: dict[str, dict] = {}
        for row in rows:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not dict:
                raise ValueError(self._prefix + "model_profiles")
            try:
                model_id = self.identity(row.get("profile_id"))
            except ValueError:
                raise ValueError(self._prefix + "model_profiles") from None
            if model_id in models:
                raise ValueError(self._prefix + "model_profiles")
            models[model_id] = row
        selected_models: set[str] = set()
        for reference in model_references:
            _protected_key.check_cancelled(cancel_event)
            selected_models.add(reference.model_profile_id)
        selected = sorted(selected_models)
        for model_id in selected:
            _protected_key.check_cancelled(cancel_event)
            if model_id not in models:
                raise ValueError(self._prefix + "model_profile")
        allowed_roles: dict[str, set[str]] = {}
        for model_id in selected:
            _protected_key.check_cancelled(cancel_event)
            role_ids = models[model_id].get("role_ids")
            if type(role_ids) is not list or len(role_ids) > _ROLES:
                raise ValueError(self._prefix + "model_profiles")
            eligible: set[str] = set()
            for role_id in role_ids:
                _protected_key.check_cancelled(cancel_event)
                try:
                    eligible.add(self.identity(role_id))
                except ValueError:
                    raise ValueError(self._prefix + "model_profiles") from None
            allowed_roles[model_id] = eligible
        for reference in model_references:
            _protected_key.check_cancelled(cancel_event)
            if reference.role_id not in allowed_roles[reference.model_profile_id]:
                raise ValueError(self._prefix + "model_eligibility")
        _protected_key.check_cancelled(cancel_event)

    def tool_schema_references(self, selected_tool_ids, rows, cancel_event):
        selected_tools = set(
            self.identities(
                selected_tool_ids, container=tuple, limit=_TOOLS, cancel_event=cancel_event
            )
        )
        if type(rows) is not tuple or len(rows) > _REFERENCES:
            raise ValueError(self._prefix + "references")
        digests: dict[str, str] = {}
        edges: dict[tuple[str, str], _ToolArtifactReference] = {}
        tools: dict[str, set[str]] = {}
        for row in rows:
            _protected_key.check_cancelled(cancel_event)
            if type(row) is not _ToolArtifactReference:
                raise ValueError(self._prefix + "references")
            tool_id = self.identity(row.tool_id)
            if type(row.field) is not str or row.field not in {
                "input_schema",
                "output_schema",
                "model_metadata",
            }:
                raise ValueError(self._prefix + "references")
            key = (tool_id, row.field)
            if key in edges:
                raise ValueError(self._prefix + "references")
            edges[key] = row
            tools.setdefault(tool_id, set()).add(row.field)
            if row.field == "model_metadata":
                continue
            identity = self.identity(row.artifact_id)
            if (
                type(row.digest) is not str
                or re.fullmatch("[a-f0-9]{64}", row.digest) is None
                or type(row.kind) is not str
                or (row.kind != "schema")
                or (type(row.digest_kind) is not str)
                or (row.digest_kind != "blob")
                or (identity in digests and digests[identity] != row.digest)
            ):
                raise ValueError(self._prefix + "references")
            digests[identity] = row.digest
        for fields in tools.values():
            _protected_key.check_cancelled(cancel_event)
            if fields != {"input_schema", "output_schema", "model_metadata"}:
                raise ValueError(self._prefix + "references")
        if len(digests) > _ARTIFACTS or set(tools) != selected_tools:
            raise ValueError(self._prefix + "references")
        return (digests, tuple(edges[key] for key in sorted(edges) if key[1] != "model_metadata"))
