"""Authenticate private desired-revision content, without admitting configuration.

Trust and expected scope are independent caller inputs. Signed commit, review and
generation values remain claims; this module neither retrieves nor approves them.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
import threading
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from ai_support import _protected_key
from ai_support.configuration import agent_configuration_profile_policy
from ai_support.configuration_agent_catalog_sources import (
    _AgentCatalogSources,
    _capture_agent_catalog_resources,
    _check_agent_catalog_sources,
    _snapshot_agent_catalog_inputs,
)
from ai_support.configuration_budget_artifacts import (
    _check_global_budget_policy,
    _check_tenant_budget_policy,
    _GlobalBudgetPolicyContent,
    _TenantBudgetPolicyContent,
)
from ai_support.configuration_core_role_dependencies import (
    _check_core_role_dependencies,
    _CoreRoleDependencies,
    _snapshot_core_dependency_inputs,
)
from ai_support.configuration_human_permissions import (
    _check_human_permission_catalog,
    _HumanPermissionCatalog,
)
from ai_support.configuration_mcp_schemas import (
    _PREFIX as _MCP_SCHEMA_PREFIX,
)
from ai_support.configuration_mcp_schemas import (
    _check_mcp_schemas,
    _McpSchemas,
)
from ai_support.configuration_model_artifacts import (
    ConfigurationModelArtifacts,
    _check_model_artifacts,
    _snapshot_model_artifacts,
)
from ai_support.configuration_protocol_references import (
    _check_native_protocol_all,
    _NativeProtocolReferences,
    _snapshot_native_connection_requests,
)
from ai_support.configuration_references import (
    ConfigurationReferences,
    _check_configuration_references,
)
from ai_support.configuration_schema_content import _snapshot_schema_bytes
from ai_support.configuration_support_instruction_sources import (
    _capture_support_instruction_resources,
    _check_support_instruction_sources,
    _select_support_instruction_sources,
    _snapshot_support_instruction_inputs,
    _SupportInstructionSources,
)
from ai_support.configuration_support_role_bindings import (
    _check_support_role_bindings,
    _snapshot_support_role_registry,
    _SupportRoleBindings,
)
from ai_support.configuration_support_skill_archives import (
    _check_support_skill_archives,
    _snapshot_support_skill_archives,
    _SupportSkillArchives,
)
from ai_support.configuration_support_skill_artifact_references import (
    _check_support_skill_artifact_references,
    _snapshot_support_skill_artifact_registry,
    _SupportSkillArtifactReferences,
)
from ai_support.configuration_support_skill_content import (
    _check_support_skill_content,
    _snapshot_support_skill_content,
    _SupportSkillContent,
)
from ai_support.configuration_support_skill_requirements import (
    _check_support_skill_requirements,
    _snapshot_support_skill_registry,
    _SupportSkillRequirements,
)
from ai_support.configuration_support_tool_schemas import (
    _PREFIX as _SUPPORT_SCHEMA_PREFIX,
)
from ai_support.configuration_support_tool_schemas import (
    _check_support_tool_schemas,
    _SupportToolSchemas,
)
from ai_support.configuration_workload_identity import (
    WorkloadIdentityDeclarations,
    _check_workload_identity_artifacts,
    _snapshot_workload_artifacts,
)
from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.human_access_catalog import capture_current_catalog
from ai_support.release_inventory import VerifiedReleaseInventory, verify_release_inventory

_SMALL_BYTES = 16 * 1024
_JSON_BYTES = 1024 * 1024
_SCHEMA_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationRevision:
    """Private immutable observations, never an admission or assembly capability."""

    revision_bytes: bytes
    payload_bytes: bytes
    revision_sha256: str
    payload_sha256: str
    schema_sha256: str
    payload_schema_sha256: str
    trust_policy_sha256: str
    public_key_spki_sha256: str
    bundle_sha256: str
    verifier_sha256: str
    repository_binding_id: str
    environment_id: str
    deployment_id: str
    signer_identity: str
    verifier_version: str = _protected_key.COSIGN_VERSION
    qualified_for_runtime: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationAssembly:
    """Private composition observations, not a signed pairing or admission grant."""

    profile_bytes: bytes
    profile_sha256: str
    schema_sha256: str
    configuration: VerifiedConfigurationRevision
    release: VerifiedReleaseInventory
    qualified_for_runtime: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationReferences:
    """Authenticated named declarations, not import or activation authority."""

    assembly: VerifiedConfigurationAssembly
    references: ConfigurationReferences
    model_artifacts: ConfigurationModelArtifacts
    human_permission_catalog: _HumanPermissionCatalog
    tenant_budget_policy: _TenantBudgetPolicyContent
    global_budget_policy: _GlobalBudgetPolicyContent
    workload_identity: WorkloadIdentityDeclarations
    qualified_for_runtime: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationProtocolReferences:
    """Authenticated native declarations, never current or runtime authority."""

    references: VerifiedConfigurationReferences
    protocol_references: _NativeProtocolReferences
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationMcpSchemas:
    """Authenticated MCP schema content, never server or runtime admission."""

    references: VerifiedConfigurationReferences
    mcp_schemas: _McpSchemas
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationAgentCatalogSources:
    """Authenticated source content, not compiled-catalog or runtime admission."""

    references: VerifiedConfigurationReferences
    catalog_sources: _AgentCatalogSources
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationCoreRoleDependencies:
    """Authenticated role dependencies, never effective authority or bundle admission."""

    catalogs: VerifiedConfigurationAgentCatalogSources
    dependencies: _CoreRoleDependencies
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportInstructionSources:
    """Authenticated selected instruction bytes, never whole-bundle admission."""

    catalogs: VerifiedConfigurationAgentCatalogSources
    support_instruction_sources: _SupportInstructionSources
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportRoleBindings:
    """Authenticated selected support-profile content, never runtime authority."""

    instructions: VerifiedConfigurationSupportInstructionSources
    support_role_bindings: _SupportRoleBindings
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportToolSchemas:
    """Authenticated selected schema content, never tool or runtime admission."""

    bindings: VerifiedConfigurationSupportRoleBindings
    support_tool_schemas: _SupportToolSchemas
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportSkillRequirements:
    """Authenticated structured skill requirements, not artifact or runtime admission."""

    bindings: VerifiedConfigurationSupportRoleBindings
    support_skill_requirements: _SupportSkillRequirements
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportSkillArtifactReferences:
    """Signed artifact references and entrypoint content, without bundle membership."""

    requirements: VerifiedConfigurationSupportSkillRequirements
    support_skill_artifact_references: _SupportSkillArtifactReferences
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportSkillArchives:
    """Selected file content and membership, without whole-bundle or runtime admission."""

    references: VerifiedConfigurationSupportSkillArtifactReferences
    support_skill_archives: _SupportSkillArchives
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedConfigurationSupportSkillContent:
    """Exact curated mandatory Markdown, without runtime admission or activation."""

    archives: VerifiedConfigurationSupportSkillArchives
    support_skill_content: _SupportSkillContent
    qualified_for_runtime: bool = dataclass_field(default=False, init=False)


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _bounded_policy(value: object, *, limit: int = _JSON_BYTES) -> tuple[dict, bytes]:
    """Detach only bounded concrete JSON, counting encoded bytes before attachment.

    Strings are immutable and containers are never deep-copied without inspection.
    No custom mapping, iterator, encoder or conversion hooks are invoked.
    """
    remaining = limit
    nodes = 0

    def consume(size: int) -> None:
        nonlocal remaining
        remaining -= size
        if remaining < 0:
            raise ValueError

    def snapshot(item, depth):
        nonlocal nodes
        nodes += 1
        if depth > 32 or nodes > 100000:
            raise ValueError
        if type(item) is dict:
            if len(item) > 100000:
                raise ValueError
            consume(2 + max(0, len(item) - 1))
            result = {}
            for key, child in item.items():
                if type(key) is not str:
                    raise ValueError
                checked_key = snapshot(key, depth + 1)
                consume(1)
                result[checked_key] = snapshot(child, depth + 1)
            return result
        if type(item) is list:
            if len(item) > 100000:
                raise ValueError
            consume(2 + max(0, len(item) - 1))
            return [snapshot(child, depth + 1) for child in item]
        if type(item) not in (str, int, float, bool, type(None)):
            raise ValueError
        if type(item) is str and len(item) > remaining:
            raise ValueError
        if type(item) is int and item.bit_length() > 54:
            raise ValueError
        consume(len(canonical_json(item)))
        return item

    try:
        result = snapshot(value, 0)
        if type(result) is not dict:
            raise ValueError
        encoded = canonical_json(result)
        if len(encoded) > limit:
            raise ValueError
    except (ValueError, TypeError, RuntimeError, RecursionError, UnicodeError):
        raise ValueError("configuration_policy") from None
    return result, encoded


def _schemas() -> tuple[dict, dict, bytes]:
    # One read binds the observed bytes and all validators to the same installed
    # canonical owner. Only the detached private copy loses the two digest fields.
    with (DATA / "schemas" / "domain.schema.json").open("rb") as stream:
        raw = stream.read(_SCHEMA_BYTES + 1)
    if not 0 < len(raw) <= _SCHEMA_BYTES:
        raise ValueError("configuration_schema")
    schema = json.loads(raw)
    payload_schema = copy.deepcopy(schema)
    spec = payload_schema["$defs"]["DeploymentProfile"]["properties"]["spec"]
    for field in ("configuration_digest", "release_manifest_digest"):
        del spec["properties"][field]
        spec["required"].remove(field)
    payload_schema["$ref"] = "#/$defs/DeploymentProfile"
    return schema, payload_schema, raw


def verify_configuration_revision(
    *,
    raw_revision: bytes,
    raw_payload: bytes,
    trust_policy: object,
    signer_identity: str,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationRevision:
    """Authenticate exact private bytes, without assembly or runtime admission."""
    _protected_key.check_cancelled(cancel_event)
    return _verify_configuration_revision(
        cancel_event=cancel_event,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        trust_policy=trust_policy,
        signer_identity=signer_identity,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
    )


def _verify_configuration_revision(
    *,
    raw_revision: bytes,
    raw_payload: bytes,
    trust_policy: object,
    signer_identity: str,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    _schema_snapshot: tuple[dict, dict, bytes] | None = None,
    cancel_event: threading.Event,
) -> VerifiedConfigurationRevision:
    """Authenticate exact canonical bytes using independently supplied scope/trust.

    The signer name selects an approved identity/key pair; it is not signed by the
    desired revision. No public-release pairing or configuration assembly occurs.
    Later consumers must invoke this verifier themselves on original inputs.
    """
    _protected_key.check_cancelled(cancel_event)
    for value, limit in (
        (raw_revision, _SMALL_BYTES),
        (raw_payload, _JSON_BYTES),
        (bundle_bytes, _JSON_BYTES),
        (public_key_pem, _SMALL_BYTES),
    ):
        _protected_key.check_cancelled(cancel_event)
        if type(value) is not bytes or not 0 < len(value) <= limit:
            raise ValueError("configuration_bytes")
    if any(
        type(value) is not str or not 1 <= len(value) <= 512
        for value in (
            signer_identity,
            expected_repository_binding_id,
            expected_environment_id,
            expected_deployment_id,
        )
    ):
        raise ValueError("configuration_scope")
    policy, policy_bytes = _bounded_policy(trust_policy)
    try:
        revision = strict_json(raw_revision)
        payload = strict_json(raw_payload)
        if canonical_json(revision) != raw_revision or canonical_json(payload) != raw_payload:
            raise ValueError
        schema, payload_schema, schema_bytes = (
            _schemas() if _schema_snapshot is None else _schema_snapshot
        )
        for definition, record in (
            ("DesiredConfigurationRevision", revision),
            ("ConfigurationTrustPolicy", policy),
        ):
            _protected_key.check_cancelled(cancel_event)
            Draft202012Validator(
                {**schema, "$ref": "#/$defs/" + definition}, format_checker=FormatChecker()
            ).validate(record)
        Draft202012Validator(payload_schema, format_checker=FormatChecker()).validate(payload)
    except (ValueError, TypeError, RecursionError, UnicodeError, ValidationError):
        raise ValueError("configuration_schema") from None
    bindings = payload["spec"]["configuration_repositories"]
    identities = [row["binding_id"] for row in bindings]
    matching = [
        row
        for row in bindings
        if row["binding_id"] == expected_repository_binding_id
        and row["environment_id"] == expected_environment_id
    ]
    if (
        revision["repository_binding_id"] != expected_repository_binding_id
        or policy["repository_binding_id"] != expected_repository_binding_id
        or revision["environment_id"] != expected_environment_id
        or policy["environment_id"] != expected_environment_id
        or payload["metadata"]["name"] != expected_deployment_id
        or len(identities) != len(set(identities))
        or len(matching) != 1
    ):
        raise ValueError("configuration_scope")
    payload_digest = _digest(raw_payload)
    if revision["configuration_digest"] != payload_digest:
        raise ValueError("configuration_binding")
    keys: dict[str, str] = {}
    for row in policy["trusted_keys"]:
        _protected_key.check_cancelled(cancel_event)
        digest, identity = row["public_key_digest"], row["signer_identity"]
        if digest in keys and keys[digest] != identity:
            raise ValueError("configuration_trust_policy")
        keys[digest] = identity
    try:
        public_pem, key_digest = _protected_key.public_key(public_key_pem)
    except ValueError:
        raise ValueError("configuration_trust_key") from None
    if keys.get(key_digest) != signer_identity:
        raise ValueError("configuration_trust_policy")
    try:
        tool_digest = _protected_key.verify_blob(
            cancel_event=cancel_event,
            raw_blob=raw_revision,
            bundle_bytes=bundle_bytes,
            public_pem=public_pem,
            key_digest=key_digest,
            cosign_executable=cosign_executable,
        )
    except ValueError as error:
        raise ValueError("configuration_" + str(error)) from None
    except RuntimeError:
        raise RuntimeError("configuration_verifier_unavailable") from None
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationRevision(
        revision_bytes=raw_revision,
        payload_bytes=raw_payload,
        revision_sha256=_digest(raw_revision),
        payload_sha256=payload_digest,
        schema_sha256=_digest(schema_bytes),
        payload_schema_sha256=_digest(canonical_json(payload_schema)),
        trust_policy_sha256=_digest(policy_bytes),
        public_key_spki_sha256=key_digest,
        bundle_sha256=_digest(bundle_bytes),
        verifier_sha256=tool_digest,
        repository_binding_id=expected_repository_binding_id,
        environment_id=expected_environment_id,
        deployment_id=expected_deployment_id,
        signer_identity=signer_identity,
    )


def verify_and_assemble_configuration(
    *,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationAssembly:
    """Verify and assemble original signed inputs without reference-closure claims."""
    _protected_key.check_cancelled(cancel_event)
    return _assemble_configuration(
        cancel_event=cancel_event,
        **{key: value for key, value in locals().items() if key != "cancel_event"},
    )[0]


def _capture_runtime_lock(*, cancel_event: threading.Event) -> bytes:
    """Read only the ordinary-wheel resource; never discover a checkout lock."""
    _protected_key.check_cancelled(cancel_event)
    path = DATA / "agent-runtime.uv.lock"
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _JSON_BYTES:
                raise ValueError
            content = stream.read(_JSON_BYTES + 1)
            after = os.fstat(stream.fileno())
            named = os.stat(path, follow_symlinks=False)

        def identity(value):
            return (
                value.st_dev,
                value.st_ino,
                value.st_mode,
                value.st_size,
                value.st_mtime_ns,
                value.st_ctime_ns,
            )

        if (
            len(content) != before.st_size
            or identity(before) != identity(after)
            or identity(after) != identity(named)
        ):
            raise ValueError
    except (OSError, ValueError):
        raise ValueError("configuration_runtime_lock_resource") from None
    _protected_key.check_cancelled(cancel_event)
    return content


def verify_configuration_references(
    *,
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationReferences:
    """Authenticate original references using the fixed internal schema capture."""
    _protected_key.check_cancelled(cancel_event)
    return _verify_configuration_references(
        cancel_event=cancel_event,
        **{key: value for key, value in locals().items() if key != "cancel_event"},
    )[0]


def verify_configuration_protocol_references(
    *,
    raw_native_connection_requests_by_connection_id: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationProtocolReferences:
    """Bind original signed bytes before checking native protocol declarations.

    The request snapshot owns bytes only. The original verifier owns signature,
    scope and schema admission; its actual result and captured schema are retained.
    The derived assembly profile is never a substitute for the signed payload.
    """
    _protected_key.check_cancelled(cancel_event)
    requests = _snapshot_native_connection_requests(
        raw_native_connection_requests_by_connection_id=raw_native_connection_requests_by_connection_id,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    references, schema_snapshot = _verify_configuration_references(
        raw_registry=raw_registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    retained_manifest = references.assembly.release.manifest.manifest_bytes
    if (
        _digest(raw_payload) != references.assembly.configuration.payload_sha256
        or retained_manifest != raw_manifest
        or _digest(raw_registry) != references.references.registry_sha256
    ):
        raise ValueError("configuration_protocol_references_originals") from None
    _protected_key.check_cancelled(cancel_event)
    protocol_references = _check_native_protocol_all(
        requests=requests,
        raw_payload=raw_payload,
        raw_manifest=retained_manifest,
        raw_registry=raw_registry,
        schema=schema_snapshot[0],
        expected_environment_id=references.assembly.configuration.environment_id,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationProtocolReferences(references, protocol_references)


def verify_configuration_agent_catalog_sources(
    *,
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationAgentCatalogSources:
    """Authenticate exact catalog sources through the original signature owner.

    Fixed packaged snapshots are captured before signature verification. Neither
    caller-supplied verification observations nor replacement resources are inputs.
    Role-catalog digests remain declarations, not proof of compiled catalog closure.
    """
    sources, registry = _snapshot_agent_catalog_inputs(
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=raw_registry,
        cancel_event=cancel_event,
    )
    packaged_sources = _capture_agent_catalog_resources(
        data=DATA, sources=sources, raw_registry=registry, cancel_event=cancel_event
    )
    references = verify_configuration_references(
        raw_registry=registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    catalog_sources = _check_agent_catalog_sources(
        profile_bytes=references.assembly.profile_bytes,
        raw_manifest=references.assembly.release.manifest.manifest_bytes,
        raw_registry=registry,
        registry_artifact_id=references.references.registry_artifact_id,
        sources=sources,
        packaged_sources=packaged_sources,
        cancel_event=cancel_event,
    )
    return VerifiedConfigurationAgentCatalogSources(references, catalog_sources)


def verify_configuration_core_role_dependencies(
    *,
    raw_core_tool_schema_bytes_by_artifact_id: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationCoreRoleDependencies:
    """Resolve selected core dependencies after both original signature paths."""
    artifacts, raw_registry = _snapshot_core_dependency_inputs(
        artifacts=raw_core_tool_schema_bytes_by_artifact_id,
        raw_registry=raw_registry,
        cancel_event=cancel_event,
    )
    catalogs = verify_configuration_agent_catalog_sources(
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=raw_registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    dependencies = _check_core_role_dependencies(
        artifacts=artifacts,
        raw_registry=raw_registry,
        profile_bytes=catalogs.references.assembly.profile_bytes,
        references=catalogs.references.references,
        manifest=catalogs.references.assembly.release.manifest,
        catalog_sources=catalogs.catalog_sources,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationCoreRoleDependencies(catalogs, dependencies)


def verify_configuration_support_instruction_sources(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationSupportInstructionSources:
    """Authenticate selected mandatory instruction sources from original inputs.

    Selection uses only authenticated catalog observations. Required packaged
    files are captured after that selection; supplied bytes never execute and
    cannot declare additional paths, roles, resource roots or admission flags.
    """
    sources = _snapshot_support_instruction_inputs(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        cancel_event=cancel_event,
    )
    catalogs = verify_configuration_agent_catalog_sources(
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=raw_registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    selection = _select_support_instruction_sources(
        catalog_sources=catalogs.catalog_sources, cancel_event=cancel_event
    )
    packaged_sources = _capture_support_instruction_resources(
        data=DATA, selection=selection, sources=sources, cancel_event=cancel_event
    )
    instructions = _check_support_instruction_sources(
        raw_manifest=catalogs.references.assembly.release.manifest.manifest_bytes,
        registry_artifact_id=catalogs.references.references.registry_artifact_id,
        catalog_sources=catalogs.catalog_sources,
        selection=selection,
        sources=sources,
        packaged_sources=packaged_sources,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportInstructionSources(catalogs, instructions)


def verify_configuration_support_role_bindings(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationSupportRoleBindings:
    """Authenticate selected support-role declarations from the original inputs.

    Preserve the original signature and instruction-content checks exactly once.
    The retained registry bytes join those observations before their roles are
    read; declared root-only constraints establish no task-root eligibility.
    Retained model references establish existence in configuration, not model
    permission or provider availability. Selected support-role eligibility is
    checked against the same authenticated profile without granting runtime access.
    """
    registry = _snapshot_support_role_registry(raw_registry, cancel_event)
    instructions = verify_configuration_support_instruction_sources(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    bindings = _check_support_role_bindings(
        raw_registry=registry,
        profile_bytes=instructions.catalogs.references.assembly.profile_bytes,
        references=instructions.catalogs.references.references,
        manifest=instructions.catalogs.references.assembly.release.manifest,
        catalog_sources=instructions.catalogs.catalog_sources,
        instruction_sources=instructions.support_instruction_sources,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportRoleBindings(instructions, bindings)


def verify_configuration_mcp_schemas(
    *,
    raw_mcp_schema_bytes_by_artifact_id: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationMcpSchemas:
    """Authenticate selected MCP schema content after the original reference path."""
    artifacts = _snapshot_schema_bytes(
        raw_mcp_schema_bytes_by_artifact_id, cancel_event, prefix=_MCP_SCHEMA_PREFIX
    )
    references = verify_configuration_references(
        raw_registry=raw_registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    schemas = _check_mcp_schemas(
        artifacts=artifacts, references=references.references, cancel_event=cancel_event
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationMcpSchemas(references, schemas)


def verify_configuration_support_tool_schemas(
    *,
    raw_tool_schema_bytes_by_artifact_id: dict[str, bytes],
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationSupportToolSchemas:
    """Verify selected input/output schemas after the original role-binding path."""
    artifacts = _snapshot_schema_bytes(
        raw_tool_schema_bytes_by_artifact_id, cancel_event, prefix=_SUPPORT_SCHEMA_PREFIX
    )
    bindings = verify_configuration_support_role_bindings(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=raw_registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    schemas = _check_support_tool_schemas(
        artifacts=artifacts, bindings=bindings.support_role_bindings, cancel_event=cancel_event
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportToolSchemas(bindings, schemas)


def verify_configuration_support_skill_requirements(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationSupportSkillRequirements:
    """Authenticate mandatory skill requirements within each role's selected profiles.

    Preserve both original signature chains and prior content checks exactly once.
    Structured requirements do not grant profiles or certify typed artifact bytes,
    entire archives, current authority or runtime admission.
    """
    registry = _snapshot_support_skill_registry(raw_registry, cancel_event)
    bindings = verify_configuration_support_role_bindings(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    requirements = _check_support_skill_requirements(
        raw_registry=registry,
        references=bindings.instructions.catalogs.references.references,
        catalog_sources=bindings.instructions.catalogs.catalog_sources,
        instruction_sources=bindings.instructions.support_instruction_sources,
        role_bindings=bindings.support_role_bindings,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportSkillRequirements(bindings, requirements)


def verify_configuration_support_skill_artifact_references(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedConfigurationSupportSkillArtifactReferences:
    """Join selected skill artifact declarations and authenticated entrypoint bytes.

    Preserve original authentication and content checks exactly once. Independent
    artifact and instruction carriers establish no bundle membership, archive
    completeness, non-entrypoint content, current grants or runtime admission.
    """
    registry = _snapshot_support_skill_artifact_registry(raw_registry, cancel_event)
    requirements = verify_configuration_support_skill_requirements(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    references = requirements.bindings.instructions.catalogs.references
    artifact_references = _check_support_skill_artifact_references(
        raw_registry=registry,
        manifest=references.assembly.release.manifest,
        references=references.references,
        instruction_sources=requirements.bindings.instructions.support_instruction_sources,
        skill_requirements=requirements.support_skill_requirements,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportSkillArtifactReferences(requirements, artifact_references)


def verify_configuration_support_skill_archives(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
    raw_skill_bundle_bytes_by_artifact_id: dict[str, bytes],
) -> VerifiedConfigurationSupportSkillArchives:
    """Authenticate exact selected archive bytes and complete selected skill files.

    Capture the separate archive map before composing the original-input verifier
    once. Unselected members receive structural checks, not content qualification.
    No archive extraction, resource reads, execution or runtime admission is added.
    """
    registry, archives = _snapshot_support_skill_archives(
        raw_registry, raw_skill_bundle_bytes_by_artifact_id, cancel_event
    )
    references = verify_configuration_support_skill_artifact_references(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    instructions = references.requirements.bindings.instructions
    verified_archives = _check_support_skill_archives(
        raw_registry=registry,
        raw_skill_bundle_bytes_by_artifact_id=archives,
        manifest=instructions.catalogs.references.assembly.release.manifest,
        artifact_references=references.support_skill_artifact_references,
        instruction_sources=instructions.support_instruction_sources,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportSkillArchives(references, verified_archives)


def verify_configuration_support_skill_content(
    *,
    raw_support_instruction_sources_by_path: dict[str, bytes],
    raw_agent_catalog_sources_by_path: dict[str, bytes],
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
    raw_skill_bundle_bytes_by_artifact_id: dict[str, bytes],
) -> VerifiedConfigurationSupportSkillContent:
    """Join selected archive files to retained reviewed mandatory Markdown sources.

    Preserve the original authentication and archive verifier exactly once.
    Opaque version labels remain declarations; no runtime authority is added.
    """
    registry = _snapshot_support_skill_content(raw_registry, cancel_event)
    archives = verify_configuration_support_skill_archives(
        raw_support_instruction_sources_by_path=raw_support_instruction_sources_by_path,
        raw_agent_catalog_sources_by_path=raw_agent_catalog_sources_by_path,
        raw_registry=registry,
        artifact_bytes_by_id=artifact_bytes_by_id,
        workload_identity_artifact_bytes_by_id=workload_identity_artifact_bytes_by_id,
        raw_permission_catalog=raw_permission_catalog,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        raw_global_budget_policy=raw_global_budget_policy,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        configuration_trust_policy=configuration_trust_policy,
        configuration_signer_identity=configuration_signer_identity,
        configuration_public_key_pem=configuration_public_key_pem,
        configuration_bundle_bytes=configuration_bundle_bytes,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        raw_manifest=raw_manifest,
        release_signature=release_signature,
        release_trust_policy=release_trust_policy,
        release_public_key_pem=release_public_key_pem,
        release_bundle_bytes=release_bundle_bytes,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        cosign_executable=cosign_executable,
        cancel_event=cancel_event,
        raw_skill_bundle_bytes_by_artifact_id=raw_skill_bundle_bytes_by_artifact_id,
    )
    _protected_key.check_cancelled(cancel_event)
    instructions = archives.references.requirements.bindings.instructions
    content = _check_support_skill_content(
        raw_registry=registry,
        manifest=instructions.catalogs.references.assembly.release.manifest,
        archives=archives.support_skill_archives,
        instruction_sources=instructions.support_instruction_sources,
        cancel_event=cancel_event,
    )
    _protected_key.check_cancelled(cancel_event)
    return VerifiedConfigurationSupportSkillContent(archives, content)


def _verify_configuration_references(
    *,
    raw_registry: bytes,
    artifact_bytes_by_id: dict[str, bytes],
    workload_identity_artifact_bytes_by_id: dict[str, bytes],
    raw_permission_catalog: bytes,
    raw_tenant_budget_policy: bytes,
    raw_global_budget_policy: bytes,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> tuple[VerifiedConfigurationReferences, tuple[dict, dict, bytes]]:
    """Authenticate declarations, selected model/budget content and human vocabulary.

    Registry bytes cannot substitute for either independent signature chain.
    One captured schema serves assembly, registry, model and budget validation.
    Exact model/catalog bytes are required; no retrieval or compatibility path.
    The fixed packaged human catalog and runtime lock are captured before either
    signature path; missing ordinary-wheel resources fail without a checkout fallback.
    """
    _protected_key.check_cancelled(cancel_event)
    arguments = {
        key: value
        for key, value in locals().items()
        if key
        not in {
            "cancel_event",
            "raw_registry",
            "artifact_bytes_by_id",
            "workload_identity_artifact_bytes_by_id",
            "raw_permission_catalog",
            "raw_tenant_budget_policy",
            "raw_global_budget_policy",
        }
    }
    if type(raw_registry) is not bytes or not 0 < len(raw_registry) <= _JSON_BYTES:
        raise ValueError("configuration_references_bytes")
    if (
        type(raw_permission_catalog) is not bytes
        or not 0 < len(raw_permission_catalog) <= _JSON_BYTES
    ):
        raise ValueError("configuration_human_permissions_bytes")
    if (
        type(raw_tenant_budget_policy) is not bytes
        or not 0 < len(raw_tenant_budget_policy) <= _JSON_BYTES
    ):
        raise ValueError("configuration_tenant_budget_bytes")
    if (
        type(raw_global_budget_policy) is not bytes
        or not 0 < len(raw_global_budget_policy) <= _JSON_BYTES
    ):
        raise ValueError("configuration_global_budget_bytes")
    artifacts = _snapshot_model_artifacts(artifact_bytes_by_id)
    workload_artifacts = _snapshot_workload_artifacts(workload_identity_artifact_bytes_by_id)
    try:
        packaged_permission_catalog = capture_current_catalog()
    except ValueError as exc:
        reason = {
            "human_access_catalog_resource": "configuration_human_permissions_resource",
            "human_access_catalog_bytes": "configuration_human_permissions_bytes",
            "human_access_catalog_json": "configuration_human_permissions_json",
        }.get(str(exc), "configuration_human_permissions_resource")
        raise ValueError(reason) from None
    runtime_lock_bytes = _capture_runtime_lock(
        cancel_event=cancel_event,
    )
    assembly, snapshot = _assemble_configuration(cancel_event=cancel_event, **arguments)
    references = _check_configuration_references(
        profile_bytes=assembly.profile_bytes,
        raw_manifest=assembly.release.manifest.manifest_bytes,
        raw_registry=raw_registry,
        schema_snapshot=snapshot,
        expected_environment_id=assembly.configuration.environment_id,
    )
    model_artifacts = _check_model_artifacts(
        artifacts=artifacts,
        raw_manifest=assembly.release.manifest.manifest_bytes,
        raw_registry=raw_registry,
        references=references,
        schema_snapshot=snapshot,
        runtime_lock_bytes=runtime_lock_bytes,
    )
    workload_identity = _check_workload_identity_artifacts(
        profile_bytes=assembly.profile_bytes,
        raw_manifest=assembly.release.manifest.manifest_bytes,
        raw_registry=raw_registry,
        schema_snapshot=snapshot,
        expected_environment_id=assembly.configuration.environment_id,
        registry_artifact_id=references.registry_artifact_id,
        artifacts=workload_artifacts,
        cancel_event=cancel_event,
    )
    human_permission_catalog = _check_human_permission_catalog(
        profile_bytes=assembly.profile_bytes,
        raw_manifest=assembly.release.manifest.manifest_bytes,
        raw_permission_catalog=raw_permission_catalog,
        packaged_permission_catalog=packaged_permission_catalog,
        registry_artifact_id=references.registry_artifact_id,
    )
    tenant_budget_policy = _check_tenant_budget_policy(
        profile_bytes=assembly.profile_bytes,
        raw_manifest=assembly.release.manifest.manifest_bytes,
        raw_tenant_budget_policy=raw_tenant_budget_policy,
        schema_snapshot=snapshot,
        expected_deployment_id=assembly.configuration.deployment_id,
    )
    global_budget_policy = _check_global_budget_policy(
        profile_bytes=assembly.profile_bytes,
        raw_manifest=assembly.release.manifest.manifest_bytes,
        raw_global_budget_policy=raw_global_budget_policy,
        tenant_budget_policy=tenant_budget_policy,
        schema_snapshot=snapshot,
        expected_deployment_id=assembly.configuration.deployment_id,
    )
    _protected_key.check_cancelled(cancel_event)
    return (
        VerifiedConfigurationReferences(
            assembly,
            references,
            model_artifacts,
            human_permission_catalog,
            tenant_budget_policy,
            global_budget_policy,
            workload_identity,
        ),
        snapshot,
    )


def _profile_projection(raw_payload, configuration_digest, release_manifest_digest):
    """Project content only; the caller retains signature and schema admission."""
    profile = strict_json(raw_payload)
    profile["spec"]["configuration_digest"] = configuration_digest
    profile["spec"]["release_manifest_digest"] = release_manifest_digest
    return profile


def _assemble_configuration(
    *,
    raw_revision: bytes,
    raw_payload: bytes,
    configuration_trust_policy: object,
    configuration_signer_identity: str,
    configuration_public_key_pem: bytes,
    configuration_bundle_bytes: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_manifest: bytes,
    release_signature: object,
    release_trust_policy: object,
    release_public_key_pem: bytes,
    release_bundle_bytes: bytes,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> tuple[VerifiedConfigurationAssembly, tuple[dict, dict, bytes]]:
    """Verify both original trust chains and assemble a schema-bound profile.

    Capture configuration validation schema once. The release verifier retains
    its separate installed manifest-shape validation. No supplied schema or
    caller-created verification record can replace either authentication path.
    """
    _protected_key.check_cancelled(cancel_event)
    for value, limit in (
        (raw_revision, _SMALL_BYTES),
        (raw_payload, _JSON_BYTES),
        (configuration_bundle_bytes, _JSON_BYTES),
        (configuration_public_key_pem, _SMALL_BYTES),
        (raw_manifest, _JSON_BYTES),
        (release_bundle_bytes, _JSON_BYTES),
        (release_public_key_pem, _SMALL_BYTES),
        (packaging_catalog_bytes, _JSON_BYTES),
        (deployment_catalog_bytes, _JSON_BYTES),
    ):
        _protected_key.check_cancelled(cancel_event)
        if type(value) is not bytes or not 0 < len(value) <= limit:
            raise ValueError("configuration_assembly_bytes")
    # Detach every mutable boundary before either validation/verification path.
    configuration_policy, _ = _bounded_policy(configuration_trust_policy)
    release_policy, _ = _bounded_policy(release_trust_policy)
    signature, _ = _bounded_policy(release_signature, limit=_SMALL_BYTES)
    snapshot = _schemas()
    configuration = _verify_configuration_revision(
        cancel_event=cancel_event,
        raw_revision=raw_revision,
        raw_payload=raw_payload,
        trust_policy=configuration_policy,
        signer_identity=configuration_signer_identity,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        public_key_pem=configuration_public_key_pem,
        bundle_bytes=configuration_bundle_bytes,
        cosign_executable=cosign_executable,
        _schema_snapshot=snapshot,
    )
    release = verify_release_inventory(
        cancel_event=cancel_event,
        raw_manifest=raw_manifest,
        detached_signature=signature,
        trust_policy=release_policy,
        public_key_pem=release_public_key_pem,
        bundle_bytes=release_bundle_bytes,
        cosign_executable=cosign_executable,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        configuration_schema_bytes=snapshot[2],
    )
    schema_digest = _digest(snapshot[2])
    if not (schema_digest == configuration.schema_sha256 == release.configuration_schema_sha256):
        raise ValueError("configuration_assembly_schema")
    profile = _profile_projection(
        configuration.payload_bytes, configuration.payload_sha256, release.manifest.manifest_sha256
    )
    try:
        Draft202012Validator(
            {**snapshot[0], "$ref": "#/$defs/DeploymentProfile"},
            format_checker=FormatChecker(),
        ).validate(profile)
        agent_configuration_profile_policy(profile, schema=snapshot[0])
        content = canonical_json(profile)
    except (ValueError, TypeError, RecursionError, UnicodeError, ValidationError):
        raise ValueError("configuration_assembly_profile") from None
    if len(content) > _JSON_BYTES:
        raise ValueError("configuration_assembly_bytes")
    assembly = VerifiedConfigurationAssembly(
        profile_bytes=content,
        profile_sha256=_digest(content),
        schema_sha256=schema_digest,
        configuration=configuration,
        release=release,
    )
    _protected_key.check_cancelled(cancel_event)
    return assembly, snapshot
