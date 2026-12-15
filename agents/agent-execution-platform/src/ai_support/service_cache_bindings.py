"""Service cache correspondence for an owner-approved request and native body.

The caller owns current workload and reservation checks, verified profile and
serializer evidence, request compilation and the atomic admission transaction.
The comparison does not establish authority, persist a receipt or dispatch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.prompt_cache_contracts import validate_cache_contract
from ai_support.prompt_cache_policy import check_cache_limits, qualified_cache_options

_REGISTRY = ContractRegistry()
_DIGEST = re.compile("[a-f0-9]{64}")
_INVALID = (ValueError, TypeError, KeyError, RecursionError, OverflowError)


@dataclass(frozen=True, slots=True, repr=False)
class ServiceCacheInputs:
    """Authenticated owner's projections, never service request parameters."""

    authority_domain: str
    current_authorized: bool
    approved_request_sha256: str
    approved_prepared_sha256: str
    profile: bytes
    wire: bytes
    serializer_digest: str
    observations: bytes
    absence_verified: bool


def _read(raw: bytes, name: str | None = None) -> dict[str, Any]:
    if type(raw) is not bytes:
        raise ValueError
    value = strict_json(raw)
    if type(value) is not dict or canonical_json(value) != raw:
        raise ValueError
    if name:
        _REGISTRY.validate(name, value)
    return value


def _choice(
    profile: dict[str, Any],
    original: dict[str, Any],
    wire: dict[str, Any],
    current: ServiceCacheInputs,
) -> dict[str, Any] | None:
    capability = profile["cache_capabilities"]
    observations = _read(current.observations)
    if capability["state"] == "not_applicable":
        body = {k: v for k, v in capability.items() if k != "capability_digest"}
        if (
            current.absence_verified is not True
            or observations
            or capability["capability_digest"] != sha256(canonical_json(body)).hexdigest()
            or profile["service_cache_policy"] is not None
            or original["service_cache_policy"] is not None
        ):
            raise ValueError
        return None
    if current.absence_verified is not False or profile["protocol"] != "responses":
        raise ValueError
    _, permitted = qualified_cache_options(
        profile=profile,
        wire=wire,
        serializer_digest=current.serializer_digest,
        effective_policy=profile["service_cache_policy"],
        observations=observations,
    )
    # Recheck the original policy against its own inventory. A later
    # relaxation cannot legitimize an invalid admission.
    prior = original["service_cache_policy"]
    if prior != profile["service_cache_policy"]:
        check_cache_limits(capability, prior)
    selected = prior["default_option_id"]
    if selected not in permitted:
        raise ValueError
    return validate_cache_contract(
        "ResolvedPromptCache",
        {
            "option": permitted[selected],
            "capability_digest": capability["capability_digest"],
            "policy_digest": sha256(canonical_json(prior)).hexdigest(),
            "selection_source": "service_profile",
        },
    )


def _record(
    request: bytes, prepared: bytes, current: ServiceCacheInputs, admitted_profile: bytes
) -> bytes:
    call = _read(request, "ServiceModelRequest")
    if type(current) is not ServiceCacheInputs or type(prepared) is not bytes:
        raise ValueError
    profile = _read(current.profile, "ModelProfile")
    wire = _read(current.wire, "ModelWireContract")
    original = _read(admitted_profile, "ModelProfile")
    if (
        current.current_authorized is not True
        or type(current.authority_domain) is not str
        or current.authority_domain != call["binding"]["authority_domain"]
        or not prepared
        or len(prepared) > wire["max_request_bytes"]
        or type(current.serializer_digest) is not str
        or not _DIGEST.fullmatch(current.serializer_digest)
        or type(current.approved_request_sha256) is not str
        or type(current.approved_prepared_sha256) is not str
        or sha256(request).hexdigest() != current.approved_request_sha256
        or sha256(prepared).hexdigest() != current.approved_prepared_sha256
        or not _DIGEST.fullmatch(call["input_digest"])
        or not _DIGEST.fullmatch(call["binding"]["policy_digest"])
        or profile != {**original, "service_cache_policy": profile["service_cache_policy"]}
        or call["model_profile_id"] != profile["profile_id"]
        or call["purpose"] not in profile["service_purposes"]
        or any(
            wire[key] != profile[key]
            for key in ("protocol", "provider_revision", "wire_contract_id")
        )
    ):
        raise ValueError
    if call["purpose"] in ("routing", "extraction"):
        if (
            profile["protocol"] != "responses"
            or call["output_limit"]["max_output_tokens"] > profile["max_output_tokens"]
        ):
            raise ValueError
    elif call["purpose"] != "embedding" or profile["protocol"] != "embeddings":
        # Scoring requires its separate Run scorer binding and evidence.
        raise ValueError
    record = {
        **{
            key: call[key]
            for key in (
                "binding",
                "request_id",
                "reservation_id",
                "model_profile_id",
                "input_digest",
            )
        },
        "request_digest": current.approved_request_sha256,
        "prepared_request_digest": current.approved_prepared_sha256,
        "profile_digest": sha256(admitted_profile).hexdigest(),
        "caching": _choice(profile, original, wire, current),
    }
    return canonical_json(validate_cache_contract("ServiceModelCacheAdmission", record))


def resolve_service_cache(*, request: bytes, prepared: bytes, current: ServiceCacheInputs) -> bytes:
    """Return canonical candidate bytes for the existing service admission owner."""
    try:
        if type(current) is not ServiceCacheInputs:
            raise ValueError
        return _record(request, prepared, current, current.profile)
    except _INVALID:
        raise ValueError("Service cache binding rejected") from None


def recheck_service_cache(
    *,
    request: bytes,
    prepared: bytes,
    current: ServiceCacheInputs,
    admitted_profile: bytes,
    admission: bytes,
    admitted_sha256: str,
) -> bytes:
    """Compare the authenticated retained admission with the current inputs."""
    try:
        if (
            type(admission) is not bytes
            or type(admitted_sha256) is not str
            or sha256(admission).hexdigest() != admitted_sha256
            or admission != _record(request, prepared, current, admitted_profile)
        ):
            raise ValueError
        return admission
    except _INVALID:
        raise ValueError("Service cache binding rejected") from None
