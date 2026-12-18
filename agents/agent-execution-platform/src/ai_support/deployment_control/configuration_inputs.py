"""Private C10 original-input and finite staged-profile boundaries.

These records are observations, not bearer capabilities or whole-release
qualification. Current authority is resolved by the SQL/coordination owners.
"""

from __future__ import annotations

import base64
import hashlib
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_support.configuration_admission import _timestamp
from ai_support.configuration_artifacts import _schemas, verify_configuration_references
from ai_support.contracts import canonical_json, strict_json
from ai_support.release_artifacts import verify_release_artifacts

from .configuration_evidence import _join, _snapshot
from .inputs import identity

MAX_INTEGER = 2**53 - 1
MODEL_PROFILE = "project-model-anonymous-synthetic-responses-v1"
PUBLICATION_PROFILE = "model-publication-component-v1"
PROFILES = (MODEL_PROFILE, PUBLICATION_PROFILE)
LOADER_BYTES = (
    "raw_revision",
    "raw_payload",
    "configuration_public_key_pem",
    "configuration_bundle_bytes",
    "raw_manifest",
    "release_public_key_pem",
    "release_bundle_bytes",
    "packaging_catalog_bytes",
    "deployment_catalog_bytes",
    "raw_registry",
    "raw_permission_catalog",
    "raw_tenant_budget_policy",
    "raw_global_budget_policy",
)
LOADER_PUBLIC = (
    "configuration_trust_policy",
    "configuration_signer_identity",
    "expected_repository_binding_id",
    "expected_environment_id",
    "expected_deployment_id",
    "release_signature",
    "release_trust_policy",
)


class PublicationError(ValueError):
    """Closed, content-free producer diagnostic."""


def require(condition, code="configuration_publication_rejected"):
    if not condition:
        raise PublicationError(code)


def digest(raw: bytes) -> str:
    require(type(raw) is bytes)
    return hashlib.sha256(raw).hexdigest()


def hex_digest(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def integer(value, minimum=1):
    require(type(value) is int and minimum <= value <= MAX_INTEGER)
    return value


def closed(value, keys):
    require(type(value) is dict and set(value) == set(keys))
    canonical_json(value)
    return value


def utc(value: datetime) -> str:
    require(isinstance(value, datetime) and value.tzinfo is not None)
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def timestamp(value):
    require(
        type(value) is str
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{6})?Z", value) is not None
    )
    return _timestamp(value)


@dataclass(frozen=True, slots=True, repr=False)
class CanonicalRecord:
    canonical_bytes: bytes

    def __post_init__(self):
        require(type(self.canonical_bytes) is bytes and 0 < len(self.canonical_bytes) <= 1024**2)
        require(canonical_json(strict_json(self.canonical_bytes)) == self.canonical_bytes)

    @property
    def digest(self):
        return digest(self.canonical_bytes)

    @property
    def record(self):
        return strict_json(self.canonical_bytes)


@dataclass(frozen=True, slots=True, repr=False)
class ConfigurationOriginalInputs:
    """Original bytes; mutable dictionaries are captured before any external I/O.

    The existing historical owner validates the closed assembly/review inputs.
    The transient reader credential is NEVER included in persisted originals.
    """

    assembly_inputs: dict
    review_inputs: dict
    raw_registry: bytes
    artifact_bytes_by_id: tuple[tuple[str, bytes], ...]
    raw_permission_catalog: bytes
    raw_tenant_budget_policy: bytes
    raw_global_budget_policy: bytes
    artifact_root: Path
    payload_paths: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True, repr=False)
class PublicationLoaderInputs:
    """Bounded original signed loader inputs; contains no executable or credential."""

    transport_bytes: bytes

    def verification_arguments(self, *, cosign_executable: Path) -> dict:
        require(
            type(self.transport_bytes) is bytes and 0 < len(self.transport_bytes) <= 32 * 1024**2
        )
        value = strict_json(self.transport_bytes, max_bytes=32 * 1024**2)
        closed(value, ("bytes", "public", "artifacts"))
        require(canonical_json(value) == self.transport_bytes)
        closed(value["bytes"], LOADER_BYTES)
        closed(value["public"], LOADER_PUBLIC)
        require(type(value["artifacts"]) is dict and len(value["artifacts"]) <= 120)
        require(isinstance(cosign_executable, Path) and cosign_executable.is_absolute())

        def decode(value):
            require(type(value) is str)
            try:
                raw = base64.b64decode(value, validate=True)
            except ValueError:
                raise PublicationError("configuration_loader_input_rejected") from None
            require(0 < len(raw) <= 1024**2)
            return raw

        return {
            **value["public"],
            **{key: decode(raw) for key, raw in value["bytes"].items()},
            "artifact_bytes_by_id": {
                identity(key): decode(raw) for key, raw in value["artifacts"].items()
            },
            "workload_identity_artifact_bytes_by_id": {},
            "cosign_executable": cosign_executable,
        }


def loader_inputs(original, capture):
    assembly, _review, _blobs, _semantic, _request, artifacts, _paths = capture
    sources = {
        **assembly,
        "raw_registry": original.raw_registry,
        "raw_permission_catalog": original.raw_permission_catalog,
        "raw_tenant_budget_policy": original.raw_tenant_budget_policy,
        "raw_global_budget_policy": original.raw_global_budget_policy,
    }
    value = {
        "bytes": {key: base64.b64encode(sources[key]).decode("ascii") for key in LOADER_BYTES},
        "public": {key: assembly[key] for key in LOADER_PUBLIC},
        "artifacts": {key: base64.b64encode(raw).decode("ascii") for key, raw in artifacts.items()},
    }
    raw = canonical_json(value)
    require(len(raw) <= 32 * 1024**2)
    return PublicationLoaderInputs(raw)


def _pairs(values, kind, maximum):
    require(type(values) is tuple and len(values) <= maximum)
    result = {}
    for row in values:
        require(type(row) is tuple and len(row) == 2)
        key, value = row
        identity(key)
        require(key not in result and type(value) is kind)
        result[key] = value
    return result


def capture_originals(original, *, operation_id, review_evidence_id, evidence_artifact_id):
    require(type(original) is ConfigurationOriginalInputs)
    assembly, review, blobs, semantic, request_digest = _snapshot(
        operation_id,
        review_evidence_id,
        evidence_artifact_id,
        original.assembly_inputs,
        original.review_inputs,
    )
    artifacts = _pairs(original.artifact_bytes_by_id, bytes, 120)
    paths = _pairs(original.payload_paths, str, 2048)
    references = (
        original.raw_registry,
        original.raw_permission_catalog,
        original.raw_tenant_budget_policy,
        original.raw_global_budget_policy,
    )
    require(all(type(raw) is bytes and 0 < len(raw) <= 1024**2 for raw in references))
    require(all(0 < len(raw) <= 1024**2 for raw in artifacts.values()))
    require(sum(map(len, artifacts.values())) <= 16 * 1024**2)
    require(isinstance(original.artifact_root, Path) and original.artifact_root.is_absolute())
    return assembly, review, blobs, semantic, request_digest, artifacts, paths


def selected_model(references, raw_registry, profile_id):
    """Only the fixed anonymous, tool-free Responses target is admissible.

    Unrelated REST/SMTP declarations remain explicitly unchecked. No integration
    or workload identity effect is selected by this profile.
    """
    profile = strict_json(references.assembly.profile_bytes)
    registry = strict_json(raw_registry)
    models = [v for v in profile["spec"]["model_profiles"] if v["profile_id"] == profile_id]
    require(len(models) == 1, "configuration_selected_model_unavailable")
    model = models[0]
    services = [v for v in profile["spec"]["services"] if v["binding_id"] == model["binding_id"]]
    require(len(services) == 1, "configuration_selected_binding_unavailable")
    service = services[0]
    # ModelProfile has no authentication-profile/provider selector. The exact
    # manifest association is joined by issue_verification, never inferred from
    # names or from ServiceTarget.definition_id equality with a provider ID.
    require(model["protocol"] == "responses")
    require(service["kind"] == "model" and not service["secret_refs"])
    require(service.get("workload_identity_binding_id") is None)
    wires = [
        v
        for v in registry["model_wire_contracts"]
        if v["wire_contract_id"] == model["wire_contract_id"]
    ]
    require(len(wires) == 1)
    wire = wires[0]
    require(
        (model["profile_id"], wire["wire_contract_id"]) in references.references.model_references
    )
    require(
        references.model_artifacts.runner_artifact is not None,
        "configuration_selected_runtime_unavailable",
    )
    return {
        "profile": MODEL_PROFILE,
        "model_profile_id": model["profile_id"],
        "model_profile_digest": digest(canonical_json(model)),
        "target_binding_id": service["binding_id"],
        "provider_binding_digest": digest(canonical_json(service)),
        "wire_contract_id": wire["wire_contract_id"],
        "wire_contract_digest": digest(canonical_json(wire)),
        "runtime_lock_sha256": references.model_artifacts.runtime_lock_sha256,
        "runtime_artifact_id": references.model_artifacts.runner_artifact[0],
        "runtime_digest": references.model_artifacts.runner_artifact[1],
        "unchecked_integration_profile_ids": list(
            references.references.unchecked_integration_profile_ids
        ),
        "excluded_effects": ["tools", "integrations", "workload_identity", "ordinary_intake"],
        "qualified_for_runtime": False,
    }


def selected_authentication(raw_registry, selected, fixture):
    registry = strict_json(raw_registry)
    matched = [
        row
        for row in registry["authentication_profiles"]
        if row["profile_id"] == fixture["authentication_profile_id"]
    ]
    require(len(matched) == 1, "configuration_selected_authentication_unavailable")
    auth = matched[0]
    require(digest(canonical_json(auth)) == fixture["authentication_profile_sha256"])
    require(auth["target"] == fixture["authentication_target"])
    require(auth["target"]["kind"] == "model_provider" and auth["auth_profile"] == "none")
    require(selected["target_binding_id"] in auth["allowed_destination_binding_ids"])
    identity(fixture["provider_profile_id"])
    return {
        "provider_profile_id": fixture["provider_profile_id"],
        "authentication_profile_id": auth["profile_id"],
        "authentication_profile_sha256": digest(canonical_json(auth)),
        "authentication_target": auth["target"],
    }


def check_cancellation(cancel_event):
    require(
        type(cancel_event) is threading.Event and not cancel_event.is_set(),
        "configuration_cancelled",
    )


def verify_originals(original, capture, observed_review, *, model_profile_id, cancel_event):
    """Perform real signatures, merged-review join and every release payload hash.

    This returns the selected component facts. It does not declare opaque release
    evidence valid or manufacture original installation/recovery lineage.
    """
    assembly, _review, blobs, semantic, _request, artifacts, paths = capture
    check_cancellation(cancel_event)
    references = verify_configuration_references(
        **assembly,
        cancel_event=cancel_event,
        raw_registry=original.raw_registry,
        artifact_bytes_by_id=artifacts,
        workload_identity_artifact_bytes_by_id={},
        raw_permission_catalog=original.raw_permission_catalog,
        raw_tenant_budget_policy=original.raw_tenant_budget_policy,
        raw_global_budget_policy=original.raw_global_budget_policy,
    )
    check_cancellation(cancel_event)
    verified = references.assembly
    retained, evidence, verification = _join(verified, observed_review, semantic, blobs)
    schema = _schemas()[2]
    require(digest(schema) == verified.schema_sha256)
    check_cancellation(cancel_event)
    closure = verify_release_artifacts(
        cancel_event=cancel_event,
        raw_manifest=assembly["raw_manifest"],
        detached_signature=assembly["release_signature"],
        trust_policy=assembly["release_trust_policy"],
        public_key_pem=assembly["release_public_key_pem"],
        bundle_bytes=assembly["release_bundle_bytes"],
        cosign_executable=assembly["cosign_executable"],
        packaging_catalog_bytes=assembly["packaging_catalog_bytes"],
        deployment_catalog_bytes=assembly["deployment_catalog_bytes"],
        configuration_schema_bytes=schema,
        artifact_root=original.artifact_root,
        payload_paths=paths,
    )
    check_cancellation(cancel_event)
    require(closure.inventory.manifest.manifest_sha256 == verified.release.manifest.manifest_sha256)
    selected = selected_model(references, original.raw_registry, model_profile_id)
    return verified, evidence, retained, verification, selected, closure


def finite_window(grant, now):
    expires = min(timestamp(grant["expires_at"]), timestamp(grant["budget"]["deadline"]))
    require(now < expires, "configuration_verification_expired")
    return expires
