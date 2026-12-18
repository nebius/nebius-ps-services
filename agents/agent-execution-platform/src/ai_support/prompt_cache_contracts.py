"""Pure prompt-cache contract and exact-profile option validation.

Inputs are observations supplied by an authenticated authority owner. These
predicates do not acquire authority, verify qualification evidence, dispatch
requests, enforce policy ceilings, or settle usage. Success establishes only
shape and exact compatibility with the supplied current observations.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry

from ai_support.contracts import canonical_json
from ai_support.prompt_cache_types import PromptCacheOption
from ai_support.prompt_cache_types import __all__ as _CACHE_CONTRACTS

# Read trusted packaged schema once, before any pure predicate is invoked.
_SCHEMA = json.loads((Path(__file__).parent / "data/schemas/domain.schema.json").read_text())
_VALIDATORS = {
    name: Draft202012Validator(
        {**_SCHEMA, "$ref": "#/$defs/" + name},
        format_checker=FormatChecker(),
        registry=Registry(),
    )
    for name in (*_CACHE_CONTRACTS, "ModelProfile", "ModelWireContract")
}
_OBSERVATION_FIELDS = frozenset(
    {
        "current_authorized",
        "qualification_verified",
        "profile_digest",
        "wire_contract_digest",
        "serializer_digest",
        "qualification_record_id",
        "model_profile_id",
        "provider_revision",
        "wire_contract_id",
        "protocol",
        "option",
        "native_fields",
    }
)
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _json_record(value: object) -> dict[str, Any]:
    """Reject non-JSON Python objects, cycles and nonfinite values without coercion."""
    if type(value) is not dict:
        raise ValueError("Expected a JSON object")

    def visit(item: object, ancestors: set[int]) -> None:
        kind = type(item)
        if item is None or kind is str or kind is bool or kind is int:
            return
        if kind is float:
            if not math.isfinite(cast(float, item)):
                raise ValueError("Nonfinite JSON value")
            return
        if (kind is not dict and kind is not list) or id(item) in ancestors:
            raise ValueError("Unsupported JSON value")
        nested = ancestors | {id(item)}
        if kind is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("JSON object keys must be strings")
            for child in item.values():
                visit(child, nested)
        elif kind is list:
            for child in item:
                visit(child, nested)

    try:
        visit(value, set())
        canonical_json(value)
    except (RecursionError, OverflowError) as exc:
        raise ValueError("Unsupported JSON structure") from exc
    return cast(dict[str, Any], value)


def _validated(name: str, value: object) -> dict[str, Any]:
    record = _json_record(value)
    try:
        _VALIDATORS[name].validate(record)
    except ValidationError as exc:
        raise ValueError("Cache contract rejected") from exc
    return record


def validate_cache_contract(name: str, value: object) -> dict[str, Any]:
    """Validate one of the ten closed cache roots and return a detached copy."""
    if type(name) is not str or name not in _CACHE_CONTRACTS:
        raise ValueError("Unknown cache contract")
    return deepcopy(_validated(name, value))


def _digest(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _native_fields(option: dict[str, Any], protocol: str) -> dict[str, Any]:
    """Compute the closed projection for comparison, without preparing a request."""
    wire, mode, ttl = option["wire_mode"], option["mode"], option["ttl"]
    if protocol not in {"responses", "messages"}:
        raise ValueError("Unsupported cache protocol")
    if protocol == "responses":
        if (wire, mode, ttl) == ("provider_default", "automatic", "provider_managed"):
            return {}
        if wire == "openai_implicit" and mode == "automatic" and ttl in {"30m", "12h"}:
            return {"prompt_cache_options": {"mode": "implicit", "ttl": ttl}}
        if (wire, mode, ttl) == ("openai_bypass", "disabled", "none"):
            return {"prompt_cache_options": {"mode": "explicit"}}
    if protocol == "messages":
        if wire == "anthropic_automatic" and mode == "automatic" and ttl in {"5m", "1h"}:
            return {"cache_control": {"type": "ephemeral", "ttl": ttl}}
        if (wire, mode, ttl) == ("anthropic_bypass", "disabled", "none"):
            return {}
    raise ValueError("Unsupported cache mode, protocol or lifetime")


def validate_cache_profile_option(
    profile: object, wire: object, option_id: str, observation: object
) -> PromptCacheOption:
    """Match exact qualified inputs; the caller owns current authority and evidence."""
    profile_record = _validated("ModelProfile", profile)
    wire_record = _validated("ModelWireContract", wire)
    observed = _json_record(observation)
    if set(observed) != _OBSERVATION_FIELDS:
        raise ValueError("Invalid cache observation fields")
    if observed["current_authorized"] is not True or observed["qualification_verified"] is not True:
        raise ValueError("Current authorization and verified qualification are required")
    for name in ("profile_digest", "wire_contract_digest", "serializer_digest"):
        value = observed[name]
        if type(value) is not str or _DIGEST.fullmatch(value) is None:
            raise ValueError("Invalid observation digest")
    if observed["profile_digest"] != _digest(profile_record):
        raise ValueError("Cache profile observation is stale")
    if observed["wire_contract_digest"] != _digest(wire_record):
        raise ValueError("Cache wire observation is stale")

    capability = profile_record["cache_capabilities"]
    if capability["state"] != "qualified":
        raise ValueError("Cache capability is not qualified")
    capability_body = {
        key: value for key, value in capability.items() if key != "capability_digest"
    }
    if capability["capability_digest"] != _digest(capability_body):
        raise ValueError("Invalid cache capability digest")
    bindings = {
        "qualification_record_id": capability["qualification_record_id"],
        "model_profile_id": profile_record["profile_id"],
        "provider_revision": profile_record["provider_revision"],
        "wire_contract_id": profile_record["wire_contract_id"],
        "protocol": profile_record["protocol"],
    }
    if any(observed[key] != value for key, value in bindings.items()):
        raise ValueError("Cache qualification observation binding mismatch")
    if any(
        wire_record[key] != profile_record[key]
        for key in ("wire_contract_id", "provider_revision", "protocol")
    ):
        raise ValueError("Cache profile and wire contract differ")
    if type(option_id) is not str or not option_id:
        raise ValueError("Invalid cache option identity")
    options = {option["option_id"]: option for option in capability["options"]}
    if len(options) != len(capability["options"]) or option_id not in options:
        raise ValueError("Missing or ambiguous cache option")
    option = options[option_id]
    observed_option = _validated("PromptCacheOption", observed["option"])
    if canonical_json(option) != canonical_json(observed_option):
        raise ValueError("Observed cache option differs from qualified profile")
    if option["mode"] == "disabled" and capability["disable_supported"] is not True:
        raise ValueError("Cache bypass is not supported")
    expected_native = _native_fields(option, profile_record["protocol"])
    if canonical_json(observed["native_fields"]) != canonical_json(expected_native):
        raise ValueError("Native cache fields differ from the qualified projection")
    return cast(PromptCacheOption, deepcopy(option))
