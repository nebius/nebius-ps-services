"""Pure selected declarations, called by the authenticating configuration facade.

No artifact retrieval, independent signature verification or runtime authority.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.configuration import _tool_definition_identities
from ai_support.configuration_native_resources import (
    NativeReviewDeclaration,
    _check_native_resource_reviews,
)
from ai_support.configuration_project_models import _check_project_model_references
from ai_support.configuration_source_capabilities import (
    SourceCapabilityReference,
    _check_source_capability_profiles,
)
from ai_support.configuration_workload_identity import _select_workload_identities
from ai_support.contracts import canonical_json, strict_json

_LIMIT = 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class ConfigurationReferences:
    """Immutable observations; never a complete-closure or activation grant."""

    profile_sha256: str
    manifest_sha256: str
    schema_sha256: str
    registry_sha256: str
    registry_content_sha256: str
    registry_artifact_id: str
    model_references: tuple[tuple[str, str], ...]
    model_service_references: tuple[tuple[str, str], ...]
    artifact_references: tuple[tuple[str, str, str, str], ...]
    mcp_references: tuple[tuple[str, str, str], ...]
    mcp_artifact_references: tuple[tuple[str, str, str, str, str, str, str], ...]
    mirror_references: tuple[tuple[str, str, str, str, str | None, str | None], ...]
    unchecked_integration_profile_ids: tuple[str, ...]
    scope: str = (
        "model-wire-mcp-artifact-access-workload-identity-and-native-review-declaration-guard"
    )
    qualified_for_runtime: bool = False
    project_model_references: tuple[tuple[str, str, str], ...] = ()
    native_review_declarations: tuple[NativeReviewDeclaration, ...] = ()
    source_capability_references: tuple[SourceCapabilityReference, ...] = ()


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _index(rows, field):
    result = {}
    for row in rows:
        identity = row[field]
        if identity in result:
            raise ValueError("configuration_references_duplicate")
        result[identity] = row
    return result


def _registry_correspondence(*, profile, manifest, raw_registry, schema):
    """Check a retained registry's exact byte and declaration joins, without I/O.

    Callers own authentication and the parsed profile/manifest schema checks.
    The returned declarations establish neither role qualification nor authority.
    """
    if type(raw_registry) is not bytes or not 0 < len(raw_registry) <= _LIMIT:
        raise ValueError("configuration_references_bytes")
    try:
        registry = strict_json(raw_registry)
        if canonical_json(registry) != raw_registry:
            raise ValueError
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/RegistryBundle"},
            format_checker=FormatChecker(),
            registry=Registry(),
        ).validate(registry)
    except (ValueError, TypeError, RecursionError, UnicodeError, ValidationError, Unresolvable):
        raise ValueError("configuration_references_registry") from None

    registry_digest = _digest(raw_registry)
    carriers = [
        row
        for row in manifest["artifacts"]
        if row["catalog_id"] == "policy:aep-policy" and row["digest"] == registry_digest
    ]
    if len(carriers) != 1 or any(
        carriers[0][key] != value
        for key, value in (
            ("kind", "policy"),
            ("origin", "first_party"),
            ("digest_kind", "blob"),
            ("transport", "https"),
        )
    ):
        raise ValueError("configuration_references_carrier")
    carrier = carriers[0]
    inner = _digest(
        canonical_json(
            {
                key: value
                for key, value in registry.items()
                if key not in {"digest", "signature_ref"}
            }
        )
    )
    if registry["digest"] != inner or profile["spec"]["policy_bundle_digest"] != inner:
        raise ValueError("configuration_references_digest")
    return registry, carrier, registry_digest, inner


def _check_configuration_references(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_registry: bytes,
    schema_snapshot,
    expected_environment_id: str,
) -> ConfigurationReferences:
    """Check bytes already authenticated by the owning verification facade.

    The private schema snapshot is captured by that owner, never a public override.
    This helper alone proves no authentication and performs no I/O.
    """
    for value in (profile_bytes, raw_manifest, raw_registry):
        if type(value) is not bytes or not 0 < len(value) <= _LIMIT:
            raise ValueError("configuration_references_bytes")
    try:
        profile = strict_json(profile_bytes)
        manifest = strict_json(raw_manifest)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError("configuration_references_registry") from None
    registry, carrier, registry_digest, inner = _registry_correspondence(
        profile=profile, manifest=manifest, raw_registry=raw_registry, schema=schema_snapshot[0]
    )

    _workload_identity_declarations(profile["spec"], expected_environment_id)
    _select_workload_identities(profile["spec"], registry, expected_environment_id)
    models = _index(profile["spec"]["model_profiles"], "profile_id")
    wires = _index(registry["model_wire_contracts"], "wire_contract_id")
    artifacts = _index(manifest["artifacts"], "artifact_id")
    model_references = []
    selected = set()
    for model in models.values():
        wire = wires.get(model["wire_contract_id"])
        if wire is None or any(
            wire[key] != model[key] for key in ("protocol", "provider_revision")
        ):
            raise ValueError("configuration_references_wire")
        model_references.append((model["profile_id"], wire["wire_contract_id"]))
        selected.add(wire["wire_contract_id"])

    references = []
    for wire_id in sorted(selected):
        wire = wires[wire_id]
        for field, kind in (
            ("request_schema", "schema"),
            ("event_schema", "schema"),
            ("execution_policy", "policy"),
        ):
            artifact_id = wire[field + "_artifact_id"]
            digest = wire[field + "_sha256"]
            artifact = artifacts.get(artifact_id)
            if (
                artifact is None
                or artifact["kind"] != kind
                or artifact["digest_kind"] != "blob"
                or artifact["digest"] != digest
                or (field == "execution_policy" and artifact_id == carrier["artifact_id"])
            ):
                raise ValueError("configuration_references_artifact")
            references.append((wire_id, field, artifact_id, digest))
    mcp, mcp_artifacts, unchecked = _mcp_references(
        profile, registry, artifacts, carrier["artifact_id"]
    )
    return ConfigurationReferences(
        profile_sha256=_digest(profile_bytes),
        manifest_sha256=_digest(raw_manifest),
        schema_sha256=_digest(schema_snapshot[2]),
        registry_sha256=registry_digest,
        registry_content_sha256=inner,
        registry_artifact_id=carrier["artifact_id"],
        model_references=tuple(sorted(model_references)),
        artifact_references=tuple(sorted(references)),
        mcp_references=mcp,
        mcp_artifact_references=mcp_artifacts,
        mirror_references=_artifact_access_references(profile, artifacts),
        unchecked_integration_profile_ids=unchecked,
        project_model_references=_check_project_model_references(
            profile,
            registry,
            expected_environment_id=expected_environment_id,
            schema=schema_snapshot[0],
        ),
        model_service_references=_model_service_references(models, profile["spec"]["services"]),
        native_review_declarations=_check_native_resource_reviews(
            profile, schema=schema_snapshot[0], expected_environment_id=expected_environment_id
        ),
        source_capability_references=_check_source_capability_profiles(
            profile=profile, registry=registry, schema=schema_snapshot[0],
            expected_environment_id=expected_environment_id,
        ),
    )


def _model_service_references(models, service_rows):
    """Resolve exact declarations only, after every preceding reference check."""
    services = _index(service_rows, "binding_id")
    references = []
    for identity, model in models.items():
        binding_id = model["binding_id"]
        if binding_id not in services:
            raise ValueError("configuration_references_model_binding")
        references.append((identity, binding_id))
    return tuple(sorted(references))


def _workload_identity_declarations(spec, expected_environment_id: str) -> None:
    """Check inventory shape before authenticated adapter and route resolution."""
    bindings = _index(spec["workload_identity_bindings"], "binding_id")
    services = _index(spec["services"], "binding_id")
    if any(row["environment_id"] != expected_environment_id for row in bindings.values()):
        raise ValueError("configuration_references_workload_identity_environment")
    for service in services.values():
        identity = service.get("workload_identity_binding_id")
        if identity is None:
            continue
        if identity not in bindings:
            raise ValueError("configuration_references_workload_identity_binding")
        if service["secret_refs"]:
            raise ValueError("configuration_references_workload_identity_mixed_auth")


def _artifact_access_references(profile, artifacts):
    access = profile["spec"].get("artifact_access")
    if access is None:
        return ()
    mirrors = _index(access["mirrors"], "artifact_id")
    credentials = _index(access["pull_credentials"], "id")
    observations = []
    for artifact_id, mirror in mirrors.items():
        artifact = artifacts.get(artifact_id)
        credential_id = mirror.get("pull_credential_id")
        if artifact is None or credential_id is not None and credential_id not in credentials:
            raise ValueError("configuration_references_artifact_access")
        reference_digest = (
            _digest(canonical_json(credentials[credential_id]["secret_ref"]))
            if credential_id is not None
            else None
        )
        observations.append(
            (
                artifact_id,
                artifact["digest"],
                artifact["kind"],
                artifact["digest_kind"],
                credential_id,
                reference_digest,
            )
        )
    return tuple(sorted(observations))


def _integration_binding_authentication(
    *,
    integration: dict,
    bindings: dict[str, dict],
    authentication: dict[str, dict],
) -> tuple[dict, dict]:
    """Return borrowed rows after the existing common declaration checks.

    Callers own schema admission and protocol-specific policy. This helper adds
    no target qualification, credential resolution or current authority.
    """
    native = integration["transport"] in {"rest", "smtp"}
    error_prefix = (
        "configuration_references_integration" if native else "configuration_references_mcp"
    )
    binding_id = integration["binding_id"]
    if binding_id not in bindings:
        raise ValueError(error_prefix + "_binding")
    auth_id = integration["authentication_profile_id"]
    auth = authentication.get(auth_id)
    if (
        auth is None
        or auth["auth_profile"] != integration["auth_profile"]
        or binding_id not in auth["allowed_destination_binding_ids"]
    ):
        raise ValueError(error_prefix + "_authentication")
    return bindings[binding_id], auth


def _mcp_references(profile, registry, artifacts, carrier_id):
    integrations = _index(profile["spec"]["integration_profiles"], "profile_id")
    bindings = _index(profile["spec"]["services"], "binding_id")
    servers = _index(registry["mcp_servers"], "server_id")
    authentication = _index(registry["authentication_profiles"], "profile_id")
    try:
        tools = _tool_definition_identities(registry["tools"])
    except ValueError:
        raise ValueError("configuration_references_duplicate") from None
    references = []
    artifact_references = set()
    unchecked = []

    def artifact(source_kind, source_id, row, field, *, schema):
        digest_field = "executable_artifact_digest" if field == "executable" else field + "_digest"
        artifact_id, digest = row[field + "_artifact_id"], row[digest_field]
        selected = artifacts.get(artifact_id)
        if (
            selected is None
            or selected["digest"] != digest
            or (schema and (selected["kind"] != "schema" or selected["digest_kind"] != "blob"))
            or (not schema and artifact_id == carrier_id)
        ):
            raise ValueError("configuration_references_mcp_artifact")
        artifact_references.add(
            (
                source_kind,
                source_id,
                field,
                artifact_id,
                digest,
                selected["kind"],
                selected["digest_kind"],
            )
        )

    for identity, integration in integrations.items():
        _, auth = _integration_binding_authentication(
            integration=integration, bindings=bindings, authentication=authentication
        )
        binding_id = integration["binding_id"]
        auth_id = integration["authentication_profile_id"]
        if integration["transport"] in {"rest", "smtp"}:
            unchecked.append(identity)
            continue
        server_id = integration["mcp_server_id"]
        server = servers.get(server_id)
        if (
            server is None
            or any(server[key] != integration[key] for key in ("transport", "protocol_revision"))
            or integration["auth_profile"] not in server["auth_profiles"]
        ):
            raise ValueError("configuration_references_mcp_server")
        if auth["target"] != {"kind": "mcp", "definition_id": server_id}:
            raise ValueError("configuration_references_mcp_authentication")
        selected_tools = []
        for tool_id in integration["tool_definition_ids"]:
            tool = tools.get(tool_id)
            if tool is None or tool["kind"] != "mcp" or tool["server_id"] != server_id:
                raise ValueError("configuration_references_mcp_tool")
            selected_tools.append(tool)
        passive = {
            tool["name"] for tool in selected_tools if tool["effect_class"] == "passive_read"
        }
        allowed = integration["allowed_read_tools"]
        if len(allowed) != len(set(allowed)) or set(allowed) != passive:
            raise ValueError("configuration_references_mcp_allowlist")
        references.extend(
            [
                (identity, "binding", binding_id),
                (identity, "server", server_id),
                (identity, "authentication", auth_id),
            ]
        )
        artifact("server", server_id, server, "configuration_schema", schema=True)
        if server["deployment"] == "managed_stdio":
            artifact("server", server_id, server, "executable", schema=False)
        for tool in selected_tools:
            references.append((identity, "tool", tool["tool_id"]))
            for field in ("input_schema", "output_schema", "model_metadata"):
                artifact("tool", tool["tool_id"], tool, field, schema=field != "model_metadata")
    return tuple(sorted(references)), tuple(sorted(artifact_references)), tuple(sorted(unchecked))
