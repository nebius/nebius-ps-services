"""Authenticated startup candidates and inert draft diagnostics, never grants."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_support._protected_key import check_cancelled
from ai_support.configuration import compile_agent_configuration
from ai_support.configuration_artifacts import _bounded_policy, verify_and_assemble_configuration
from ai_support.contracts import canonical_json

RULE_PROFILE = "agent-validation-v1"
MAX_INPUT_BYTES = 16 * 1024 * 1024
_JSON_BYTES = 1024 * 1024
_SMALL_BYTES = 16 * 1024
_BLOBS = {
    "raw_revision": _SMALL_BYTES,
    "raw_payload": _JSON_BYTES,
    "configuration_public_key_pem": _SMALL_BYTES,
    "configuration_bundle_bytes": _JSON_BYTES,
    "raw_manifest": _JSON_BYTES,
    "release_public_key_pem": _SMALL_BYTES,
    "release_bundle_bytes": _JSON_BYTES,
    "packaging_catalog_bytes": _JSON_BYTES,
    "deployment_catalog_bytes": _JSON_BYTES,
}
_POLICIES = {
    "configuration_trust_policy": _JSON_BYTES,
    "release_trust_policy": _JSON_BYTES,
    "release_signature": _SMALL_BYTES,
}
_TEXT = {"repository_binding_id", "configuration_signer_identity", "cosign_executable"}
_LIMITS = (
    "max_helpers",
    "max_parallel_helpers",
    "max_depth",
    "max_model_calls",
    "max_cost_microunits",
    "max_duration_seconds",
)

# The helper budget fields share their names with the corresponding safeguards.
DRAFT_INTEGER_FIELDS = frozenset(
    (*_LIMITS, "agent_revision", "configuration_revision", "max_output_tokens")
)


@dataclass(frozen=True, slots=True, repr=False)
class _Candidate:
    profile_bytes: bytes
    identity_bytes: bytes


def load_validation_candidate(
    raw,
    deployment_profile,
    *,
    environment_id,
    release_id,
    public_origin,
    cancel_event: threading.Event,
) -> _Candidate | None:
    """Authenticate original bytes before pools open; retain no caller containers."""
    check_cancelled(cancel_event)
    if raw is None:
        return None
    try:
        if type(raw) is not dict or set(raw) != _BLOBS.keys() | _POLICIES.keys() | _TEXT:
            raise ValueError
        arguments: dict[str, Any] = {}
        total = 0
        for name, limit in _BLOBS.items():
            value = raw[name]
            if type(value) is not bytes or not 0 < len(value) <= limit:
                raise ValueError
            arguments[name] = value
            total += len(value)
        for name, limit in _POLICIES.items():
            value, encoded = _bounded_policy(raw[name], limit=limit)
            arguments[name] = value
            total += len(encoded)
        for name in _TEXT:
            value = raw[name]
            limit = 4096 if name == "cosign_executable" else 512
            if type(value) is not str or not 0 < len(value) <= limit or "\x00" in value:
                raise ValueError
            total += len(value.encode("utf-8", "strict"))
        for value in (environment_id, release_id, public_origin):
            if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
                raise ValueError
            total += len(value.encode("utf-8", "strict"))
        profile, profile_bytes = _bounded_policy(deployment_profile)
        total += len(profile_bytes)
        if total > MAX_INPUT_BYTES:
            raise ValueError
        arguments.update(
            configuration_signer_identity=raw["configuration_signer_identity"],
            cosign_executable=Path(raw["cosign_executable"]),
            expected_repository_binding_id=raw["repository_binding_id"],
            expected_environment_id=environment_id,
            expected_deployment_id=profile["metadata"]["name"],
        )
        assembled = verify_and_assemble_configuration(**arguments, cancel_event=cancel_event)
        check_cancelled(cancel_event)
        if (
            assembled.profile_bytes != profile_bytes
            or profile["spec"]["public_origin"] != public_origin
            or assembled.release.manifest.release_id != release_id
        ):
            raise ValueError
        configuration, release = assembled.configuration, assembled.release
        manifest = release.manifest
        identity = {
            "repository_binding_id": configuration.repository_binding_id,
            "environment_id": configuration.environment_id,
            "deployment_id": configuration.deployment_id,
            "release_id": manifest.release_id,
            "configuration_revision_sha256": configuration.revision_sha256,
            "configuration_payload_sha256": configuration.payload_sha256,
            "deployment_profile_sha256": assembled.profile_sha256,
            "release_manifest_sha256": manifest.manifest_sha256,
            "schema_sha256": assembled.schema_sha256,
            "payload_schema_sha256": configuration.payload_schema_sha256,
            "packaging_catalog_sha256": release.packaging_catalog_sha256,
            "deployment_catalog_sha256": release.deployment_catalog_sha256,
            "configuration_trust_policy_sha256": configuration.trust_policy_sha256,
            "configuration_public_key_sha256": configuration.public_key_spki_sha256,
            "configuration_bundle_sha256": configuration.bundle_sha256,
            "configuration_signer_identity": configuration.signer_identity,
            "configuration_verifier_sha256": configuration.verifier_sha256,
            "release_trust_policy_sha256": manifest.trust_policy_sha256,
            "release_public_key_sha256": manifest.public_key_spki_sha256,
            "release_bundle_sha256": manifest.bundle_sha256,
            "release_signature_sha256": manifest.detached_signature_sha256,
            "release_signer_identity": manifest.signer_identity,
            "release_verifier_sha256": manifest.verifier_sha256,
        }
        identity_bytes = canonical_json(identity)
        if len(identity_bytes) > _SMALL_BYTES:
            raise ValueError
        return _Candidate(assembled.profile_bytes, identity_bytes)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, OverflowError, RecursionError):
        raise ValueError("Invalid protected agent validation candidate") from None


def check_configuration(settings, candidate: _Candidate | None):
    """Return detached diagnostics; absent current owners cannot be supplied as facts."""
    blockers = {"model_authority_unavailable"}
    identity = None
    compiled = None
    if candidate is None:
        blockers.add("configuration_unavailable")
    else:
        if type(candidate) is not _Candidate:
            raise ValueError("Invalid agent validation candidate")
        identity = json.loads(candidate.identity_bytes)
        try:
            compiled = compile_agent_configuration(settings, json.loads(candidate.profile_bytes))
        except ValueError:
            blockers.add("configuration_reference_invalid")
    safeguards = settings["safeguards"]
    if (
        any(type(safeguards[key]) is not int for key in _LIMITS)
        or safeguards["max_parallel_helpers"] > safeguards["max_helpers"]
    ):
        blockers.add("safeguard_limits_invalid")
    elif compiled is not None:
        budget = compiled["budget_profile"]
        if (
            safeguards["max_model_calls"] > budget["max_model_calls"]
            or safeguards["max_cost_microunits"] > budget["max_cost_microunits"]
            or safeguards["max_duration_seconds"] * 1000 > budget["max_duration_ms"]
            or safeguards["max_helpers"] > budget["max_children"]
            or safeguards["max_parallel_helpers"] > budget["max_parallel_children"]
        ):
            blockers.add("requested_budget_exceeds_profile")
    if settings["extension_installation_ids"] or settings["tool_selections"]:
        blockers.add("installation_authority_unavailable")
    if (
        settings["reference_selections"]
        or settings["helpers"]
        or settings["scorer_selection"]
        or safeguards["private_connection_ids"]
        or safeguards["public_web"] != "off"
        or safeguards["workspace_files"] != "none"
        or safeguards["code_execution"] != "off"
        or safeguards["code_egress"] != "none"
        or safeguards["code_destination_ids"]
        or safeguards["external_effects"] != "none"
        or safeguards["memory"] != "off"
        or safeguards["background_eligible"]
        or safeguards["optional_helpers"]
    ):
        blockers.add("capability_authority_unavailable")
    return {
        "rule_profile": RULE_PROFILE,
        "outcome": "draft",
        "blocking_codes": sorted(blockers),
        "candidate": identity,
        "template_catalog_sha256": compiled["catalog_sha256"] if compiled else None,
    }
