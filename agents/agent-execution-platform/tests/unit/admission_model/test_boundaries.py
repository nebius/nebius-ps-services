"""Additional source-contract boundaries using the frozen oracle's fixtures."""

import json
from copy import deepcopy

import pytest
from tests.unit.test_model_policy_oracle import digest, fixture, invoke

from ai_support.contracts import canonical_json


def test_result_is_detached_from_observation_and_manifest():
    policy, wire, request, observation = fixture()
    before = deepcopy((policy, wire, request, observation))
    admitted = invoke(policy, wire, request, observation)
    admitted["tools"][0]["name"] = "changed-after-admission"
    assert (policy, wire, request, observation) == before


@pytest.mark.parametrize("value", [True, 32.0, "32"])
def test_body_comparison_preserves_scalar_types_even_under_a_broad_schema(value):
    policy, wire, request, observation = fixture()
    observation["request_schema"]["properties"]["max_output_tokens"] = {}
    wire["request_schema_sha256"] = digest(observation["request_schema"])
    request["max_output_tokens"] = value
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation, raw=json.dumps(request).encode())


def test_object_order_and_equivalent_string_escapes_are_allowed():
    policy, wire, request, observation = fixture()
    request["input"][0]["content"] = "Text with café"
    observation["expected_request"] = deepcopy(request)
    reordered = dict(reversed(list(request.items())))
    raw = json.dumps(reordered, ensure_ascii=True, indent=4).encode()
    assert invoke(policy, wire, request, observation, raw=raw) == request


@pytest.mark.parametrize("location", ["policy", "sdk", "wire"])
def test_integral_floats_do_not_satisfy_integer_policy_fields(location):
    policy, wire, request, observation = fixture()
    if location == "policy":
        policy["sdk_max_retries"] = 0.0
    elif location == "sdk":
        policy["sdk_policy"]["max_turns"] = 10.0
    else:
        wire["max_json_depth"] = 16.0
    wire["execution_policy_sha256"] = digest(policy)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation)


def test_manifest_scalar_types_are_bound_even_when_canonical_digest_is_unchanged():
    policy, wire, request, observation = fixture()
    request["tools"][0]["parameters"]["maxProperties"] = 1
    observation["tool_manifest"] = deepcopy(request["tools"])
    policy["client_tool_manifest_sha256"] = digest(observation["tool_manifest"])
    wire["execution_policy_sha256"] = digest(policy)
    request["tools"][0]["parameters"]["maxProperties"] = 1.0
    observation["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation)


def test_hosted_tool_cannot_be_enabled_by_matching_artifact_and_body():
    policy, wire, request, observation = fixture()
    request["tools"] = [{"type": "web_search"}]
    observation["tool_manifest"] = deepcopy(request["tools"])
    observation["expected_request"] = deepcopy(request)
    policy["client_tool_manifest_sha256"] = digest(observation["tool_manifest"])
    wire["execution_policy_sha256"] = digest(policy)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation)


def test_request_size_uses_exact_wire_limit_including_whitespace():
    policy, wire, request, observation = fixture()
    raw = canonical_json(request)
    wire["max_request_bytes"] = len(raw)
    assert invoke(policy, wire, request, observation, raw=raw) == request
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation, raw=raw + b" ")


def test_admitted_wire_limit_can_exceed_registry_parser_default():
    policy, wire, request, observation = fixture()
    request["input"][0]["content"] = "x" * (1024 * 1024)
    observation["expected_request"] = deepcopy(request)
    wire["max_request_bytes"] = 2 * 1024 * 1024
    assert invoke(policy, wire, request, observation) == request


def test_depth_bound_uses_the_wire_limit_above_32():
    policy, wire, request, observation = fixture()
    value = "leaf"
    for _ in range(40):
        value = [value]
    request["input"] = value
    observation["expected_request"] = deepcopy(request)
    observation["request_schema"]["properties"]["input"] = {"type": "array"}
    wire["request_schema_sha256"] = digest(observation["request_schema"])
    wire["max_json_depth"] = 41
    assert invoke(policy, wire, request, observation) == request
    wire["max_json_depth"] = 40
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation)


def test_local_pinned_schema_reference_is_resolved_in_memory():
    policy, wire, request, observation = fixture()
    schema = observation["request_schema"]
    schema["$defs"] = {"output_limit": schema["properties"]["max_output_tokens"]}
    schema["properties"]["max_output_tokens"] = {"$ref": "#/$defs/output_limit"}
    wire["request_schema_sha256"] = digest(schema)
    assert invoke(policy, wire, request, observation) == request
    request["max_output_tokens"] = 32.0
    observation["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation)


@pytest.mark.parametrize("reference", ["https://example.invalid/schema", "file:///unavailable"])
def test_schema_reference_cannot_fetch_network_or_filesystem(reference):
    policy, wire, request, observation = fixture()
    observation["request_schema"]["properties"]["input"] = {"$ref": reference}
    wire["request_schema_sha256"] = digest(observation["request_schema"])
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation)


def test_invalid_pinned_schema_is_a_sanitized_denial():
    policy, wire, request, observation = fixture()
    observation["request_schema"]["properties"]["input"] = {"type": "invalid-schema-type"}
    wire["request_schema_sha256"] = digest(observation["request_schema"])
    with pytest.raises(ValueError, match="^Model request admission rejected$"):
        invoke(policy, wire, request, observation)


@pytest.mark.parametrize("raw", [b'{"x":1e999}', b"[", b"null", b'"text"', b"[]"])
def test_nonfinite_overflow_and_nonobject_raw_bodies_deny(raw):
    policy, wire, request, observation = fixture()
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation, raw=raw)


def test_current_authorization_denial_precedes_body_validation():
    policy, wire, request, observation = fixture()
    observation["authorized"] = False
    with pytest.raises(ValueError):
        invoke(policy, wire, request, observation, raw=b"not-json")
