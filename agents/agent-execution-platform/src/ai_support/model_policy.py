"""Pure Responses admission over observations supplied by the trusted owner.

Import loads the delivered contract registry. Admission itself performs no I/O,
signature verification, provider dispatch or input mutation. An accepted body is
only a predicate result; the integrating owner must obtain authentic observations
and enforce its current authorization, lineage and transaction fences.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, SchemaError, ValidationError
from jsonschema.validators import extend
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.contracts import ContractRegistry, canonical_json

_CONTRACTS = ContractRegistry()
_REQUEST_VALIDATOR = extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)
_OBSERVATION_FIELDS = frozenset(
    {
        "authorized",
        "policy_verified",
        "wire_qualified",
        "runtime_digest",
        "provider_revision",
        "wire_contract_id",
        "execution_policy_artifact_id",
        "request_schema_artifact_id",
        "request_schema",
        "tool_manifest_artifact_id",
        "tool_manifest",
        "expected_request",
    }
)
_REMOTE_REFERENCE_FIELDS = frozenset({"file_id", "file_url", "image_url", "audio_url", "video_url"})


def _walk_json(value: Any, max_depth: int | None = None):
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if max_depth is not None and depth > max_depth:
            raise ValueError("Request exceeds JSON depth limit")
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("JSON object keys must be strings")
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) not in (str, int, float, bool, type(None)):
            raise ValueError("Expected JSON values")
        yield item


def _artifact_digest(value: Any) -> str:
    # Canonical encoding rejects nonfinite numbers, invalid Unicode and cycles.
    encoded = canonical_json(value)
    for _ in _walk_json(value):
        pass
    return hashlib.sha256(encoded).hexdigest()


def _same_json(left: Any, right: Any) -> bool:
    """JSON equality that also preserves scalar types and ordered arrays."""
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return left.keys() == right.keys() and all(
            _same_json(value, right[key]) for key, value in left.items()
        )
    if type(left) is list:
        return len(left) == len(right) and all(
            _same_json(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def _unique_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("Nonfinite JSON")


def _plan_integer(token: str) -> int:
    # JSON already rejects leading zeroes. Signed zero would be lost by int().
    if token == "-0":
        raise ValueError("Changed integer representation")
    return int(token)


def _plan_float(token: str) -> float:
    # Compare the token before rounding can hide different request bytes.
    value = float(token)
    if canonical_json(value) != token.encode("ascii"):
        raise ValueError("Changed number representation")
    return value


def _validate_policy(policy: dict, wire: dict) -> None:
    _CONTRACTS.validate("ModelExecutionPolicy", policy)
    _CONTRACTS.validate("ModelWireContract", wire)
    sdk = policy["sdk_policy"]
    integer_fields = [
        policy["sdk_max_retries"],
        sdk["max_turns"],
        sdk["client_max_retries"],
        sdk["sdk_paid_retries"],
        *(value for key, value in wire.items() if key.startswith("max_")),
    ]
    if any(type(value) is not int for value in integer_fields):
        raise ValueError("Policy and wire limits require exact integers")
    if policy["provider_store"] is not False or policy["provider_background"] is not False:
        raise ValueError("Provider persistence must be disabled")
    if wire["protocol"] != "responses":
        raise ValueError("A separately qualified Responses contract is required")


def _validate_bindings(policy: dict, wire: dict, observation: dict) -> None:
    if not (policy["runtime_digest"] == wire["runtime_digest"] == observation["runtime_digest"]):
        raise ValueError("Runtime identity mismatch")
    for field in (
        "provider_revision",
        "wire_contract_id",
        "execution_policy_artifact_id",
        "request_schema_artifact_id",
    ):
        if not _same_json(wire[field], observation[field]):
            raise ValueError("Qualified artifact identity mismatch")
    if not _same_json(
        policy["client_tool_manifest_artifact_id"], observation["tool_manifest_artifact_id"]
    ):
        raise ValueError("Tool manifest identity mismatch")
    for value, expected in (
        (policy, wire["execution_policy_sha256"]),
        (observation["request_schema"], wire["request_schema_sha256"]),
        (observation["tool_manifest"], policy["client_tool_manifest_sha256"]),
    ):
        if _artifact_digest(value) != expected:
            raise ValueError("Pinned artifact digest mismatch")


def _validate_request_policy(request: dict, manifest: list) -> None:
    if request.get("store") is not False or request.get("background") is not False:
        raise ValueError("Explicit store and background denial is required")
    if request.get("truncation") != "disabled":
        raise ValueError("Automatic truncation must be disabled")
    if {"previous_response_id", "conversation"}.intersection(request):
        raise ValueError("Provider conversation references are forbidden")
    if type(manifest) is not list or not _same_json(request.get("tools"), manifest):
        raise ValueError("Tools must match the exact approved manifest")
    names = set()
    for tool in manifest:
        if (
            type(tool) is not dict
            or tool.get("type") != "function"
            or type(tool.get("name")) is not str
            or not tool["name"]
            or tool["name"] in names
        ):
            raise ValueError("Only distinct approved client function tools are permitted")
        names.add(tool["name"])
    # Inspect input structures, not text or JSON schemas in tool definitions.
    for item in _walk_json(request["input"]):
        if type(item) is dict and (
            _REMOTE_REFERENCE_FIELDS.intersection(item) or item.get("type") == "item_reference"
        ):
            raise ValueError("Remote input and file references are forbidden")


def admit_response(
    policy: dict, wire_contract: dict, request_bytes: bytes, observation: dict
) -> dict:
    """Return a newly decoded admitted body, or raise ValueError without mutation.

    Authorization, signature verification and wire qualification observations
    must be actual booleans from the trusted integrating owner. They are checked
    here, never established here. Byte limits precede parsing; schema references
    resolve solely in memory. Errors contain no submitted request content.
    """
    try:
        if type(observation) is not dict or not _OBSERVATION_FIELDS.issubset(observation):
            raise ValueError("Missing trusted observation")
        if any(
            observation[field] is not True
            for field in ("authorized", "policy_verified", "wire_qualified")
        ):
            raise ValueError("Current trusted authorization and qualification are required")
        if type(policy) is not dict or type(wire_contract) is not dict:
            raise ValueError("Expected policy and wire contract objects")
        _validate_policy(policy, wire_contract)
        _validate_bindings(policy, wire_contract, observation)
        if (
            type(request_bytes) is not bytes
            or len(request_bytes) > wire_contract["max_request_bytes"]
        ):
            raise ValueError("Expected a bounded actual request byte body")
        request = json.loads(
            request_bytes.decode("utf-8", errors="strict"),
            object_pairs_hook=_unique_members,
            parse_int=_plan_integer,
            parse_float=_plan_float,
            parse_constant=_reject_constant,
        )
        for _ in _walk_json(request, wire_contract["max_json_depth"]):
            pass
        _artifact_digest(request)
        _artifact_digest(observation["expected_request"])
        if not _same_json(request, observation["expected_request"]):
            raise ValueError("Actual request differs from trusted preparation")
        _CONTRACTS.validate("ResponsesWireRequest", request)
        schema = observation["request_schema"]
        if (
            type(schema) is not dict
            or schema.get("$schema", "https://json-schema.org/draft/2020-12/schema")
            != "https://json-schema.org/draft/2020-12/schema"
        ):
            raise ValueError("Expected a pinned draft 2020-12 request schema")
        _REQUEST_VALIDATOR.check_schema(schema)
        _REQUEST_VALIDATOR(schema, registry=Registry(), format_checker=FormatChecker()).validate(
            request
        )
        _validate_request_policy(request, observation["tool_manifest"])
        return request
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        SchemaError,
        ValidationError,
        Unresolvable,
    ):
        raise ValueError("Model request admission rejected") from None
