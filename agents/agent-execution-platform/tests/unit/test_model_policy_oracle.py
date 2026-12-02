"""W-01-C3/X-34 pure Responses admission; no provider/signature proof.

API admit_response(policy, wire_contract, request_bytes, observation) returns
the decoded admitted request or raises ValueError. All arguments stay unchanged.
Artifact/signature/qualification facts are trusted integrating-owner inputs;
this unit predicate never creates those facts or accesses a provider.
Sources: ModelExecutionPolicy, SDKRuntimePolicy, ModelWireContract; behavior/
agent-execution-and-skills.md native Responses contract.
"""

import hashlib
import json
from copy import deepcopy

import pytest

from ai_support import model_policy as owner
from ai_support.contracts import ContractRegistry, canonical_json


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def sdk_policy():
    return {
        "framework": "openai-agents",
        "integration_baseline": "0.24.0",
        "runner_entrypoint": "Runner.run_streamed",
        "model_adapter": "public_Model_wrapper_OpenAIResponsesModel",
        "max_turns": 10,
        "client_max_retries": 0,
        "sdk_paid_retries": 0,
        "history": "application_explicit",
        "run_state": "same_epoch_memory_only",
        "capabilities": ["Filesystem", "Shell"],
        "session_lifecycle": "controller_injected_live_session",
        "backend_seam": "BaseSandboxSession._exec_internal",
        "compaction": "disabled",
        "summaries": "disabled",
        "notebook_memory": "disabled",
        "automatic_skills": "disabled",
        "image_output": "disabled",
        "handoffs": "disabled",
        "nested_agents": "disabled",
        "hosted_tools": "disabled",
        "tracing_export": "disabled",
        "shell_mode": "one_shot_no_pty",
        "patch_transport": "function_json_patch_string",
        "batch_disposition": "all_calls_before_resume",
        "dependency_closure_sha256": "d" * 64,
        "capability_closure_sha256": "e" * 64,
    }


def fixture():
    tool = {
        "type": "function",
        "name": "inspect_fixture",
        "description": "Read synthetic fixture",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "strict": True,
    }
    request = {
        "model": "fixture-model",
        "input": [{"role": "user", "content": "Inspect fixture"}],
        "tools": [tool],
        "store": False,
        "background": False,
        "truncation": "disabled",
        "max_output_tokens": 32,
        "stream": True,
    }
    # A synthetic pinned schema proves strict schema consumption, not vendor
    # qualification. Real qualified profile/schema artifacts remain required.
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "model": {"type": "string"},
            "input": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "role": {"enum": ["user", "assistant", "system"]},
                        "content": {"type": "string"},
                    },
                    "required": ["role", "content"],
                    "additionalProperties": False,
                },
            },
            "tools": {"type": "array"},
            "store": {"const": False},
            "background": {"const": False},
            "truncation": {"const": "disabled"},
            "max_output_tokens": {"type": "integer", "minimum": 1},
            "stream": {"type": "boolean"},
        },
        "required": list(request),
        "additionalProperties": False,
    }
    policy = {
        "policy_id": "policy-fixture",
        "runtime_digest": "a" * 64,
        "provider_executed_tools": "deny",
        "client_tool_manifest_artifact_id": "tools-fixture",
        "client_tool_manifest_sha256": digest([tool]),
        "remote_input_references": "deny",
        "provider_conversation_state": "disabled",
        "provider_store": False,
        "provider_background": False,
        "automatic_truncation": "disabled",
        "sdk_max_retries": 0,
        "tool_dispatch": "completed_response_only",
        "input_authority": "trusted_preparation",
        "sdk_policy": sdk_policy(),
    }
    wire = {
        "wire_contract_id": "wire-fixture",
        "protocol": "responses",
        "request_schema_artifact_id": "schema-fixture",
        "request_schema_sha256": digest(schema),
        "event_schema_artifact_id": "events-fixture",
        "event_schema_sha256": "b" * 64,
        "schema_dialect": "json-schema-2020-12",
        "runtime_digest": "a" * 64,
        "provider_revision": "fixture-v1",
        "supports_stable_request_id": False,
        "supports_remote_cancel": False,
        "evidence_record_id": "qualification-fixture",
        "execution_policy_artifact_id": "policy-fixture-artifact",
        "execution_policy_sha256": digest(policy),
        "max_request_bytes": 65536,
        "max_response_events": 100,
        "max_response_bytes": 65536,
        "max_event_bytes": 4096,
        "max_argument_bytes": 1024,
        "max_json_depth": 16,
    }
    observed = {
        "authorized": True,
        "policy_verified": True,
        "wire_qualified": True,
        "runtime_digest": "a" * 64,
        "provider_revision": "fixture-v1",
        "wire_contract_id": "wire-fixture",
        "execution_policy_artifact_id": "policy-fixture-artifact",
        "request_schema_artifact_id": "schema-fixture",
        "request_schema": schema,
        "tool_manifest_artifact_id": "tools-fixture",
        "tool_manifest": [tool],
        "expected_request": deepcopy(request),
    }
    return policy, wire, request, observed


def invoke(policy, wire, request, observed, *, raw=None):
    data = canonical_json(request) if raw is None else raw
    inputs = (policy, wire, data, observed)
    before = deepcopy(inputs)
    try:
        return owner.admit_response(*inputs)
    finally:
        assert inputs == before


def test_valid_exact_responses_profile_and_wire():
    policy, wire, request, obs = fixture()
    ContractRegistry().validate("ModelExecutionPolicy", policy)
    ContractRegistry().validate("ModelWireContract", wire)
    assert invoke(policy, wire, request, obs) == request
    assert invoke(policy, wire, request, obs, raw=json.dumps(request, indent=2).encode()) == request


@pytest.mark.parametrize("field", list(fixture()[3]))
def test_missing_trusted_binding_denies(field):
    policy, wire, request, obs = fixture()
    del obs[field]
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("authorized", False),
        ("authorized", 1),
        ("policy_verified", False),
        ("policy_verified", 1),
        ("wire_qualified", False),
        ("wire_qualified", 1),
        ("runtime_digest", "f" * 64),
        ("provider_revision", "other"),
        ("wire_contract_id", "other"),
        ("execution_policy_artifact_id", "other"),
        ("request_schema_artifact_id", "other"),
        ("tool_manifest_artifact_id", "other"),
    ],
)
def test_each_identity_and_actual_trust_observation_is_required(field, value):
    policy, wire, request, obs = fixture()
    obs[field] = value
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("provider_store", True),
        ("provider_store", 0),
        ("provider_background", 0),
        ("sdk_max_retries", False),
        ("sdk_max_retries", 1),
        ("automatic_truncation", "auto"),
        ("provider_executed_tools", "allow"),
        ("remote_input_references", "allow"),
        ("provider_conversation_state", "enabled"),
        ("tool_dispatch", "streaming"),
        ("input_authority", "model"),
        ("unknown", "unreviewed"),
    ],
)
def test_policy_shape_and_scalar_types_are_strict_even_with_matching_digest(field, value):
    policy, wire, request, obs = fixture()
    policy[field] = value
    wire["execution_policy_sha256"] = digest(policy)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_turns", True),
        ("max_turns", 0),
        ("client_max_retries", False),
        ("sdk_paid_retries", 1),
        ("history", "provider_session"),
        ("capabilities", ["Shell", "Filesystem"]),
        ("hosted_tools", "enabled"),
        ("integration_baseline", "unqualified"),
        ("extra", True),
    ],
)
def test_sdk_policy_is_part_of_exact_contract(field, value):
    policy, wire, request, obs = fixture()
    policy["sdk_policy"][field] = value
    wire["execution_policy_sha256"] = digest(policy)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize("target", ["policy", "schema", "manifest"])
def test_artifact_bytes_must_match_pinned_digest(target):
    policy, wire, request, obs = fixture()
    if target == "policy":
        policy["policy_id"] = "different"
    elif target == "schema":
        obs["request_schema"]["title"] = "different"
    else:
        obs["tool_manifest"][0]["description"] = "different"
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "protocol", ["messages", "embeddings", "typed_scoring", "chat_completions"]
)
def test_other_protocols_cannot_fall_through_responses(protocol):
    policy, wire, request, obs = fixture()
    wire["protocol"] = protocol
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("store", True),
        ("store", 0),
        ("background", True),
        ("background", 0),
        ("truncation", "auto"),
        ("previous_response_id", "prior-fixture"),
        ("conversation", "conversation-fixture"),
        ("unexpected", 1),
        ("max_output_tokens", True),
        ("max_output_tokens", 32.0),
    ],
)
def test_actual_request_rejects_forbidden_or_coerced_values(field, value):
    policy, wire, request, obs = fixture()
    request[field] = value
    obs["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize("field", ["store", "background", "truncation"])
def test_required_denial_flags_are_explicit(field):
    policy, wire, request, obs = fixture()
    del request[field]
    obs["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "tool",
    [
        {"type": "web_search"},
        {"type": "file_search"},
        {"type": "code_interpreter"},
        {"type": "function", "name": "unknown"},
    ],
)
def test_hosted_and_unapproved_client_tools_rejected(tool):
    policy, wire, request, obs = fixture()
    request["tools"] = [tool]
    obs["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "content",
    [
        {"type": "input_image", "image_url": "https://example.invalid/fixture"},
        {"type": "input_file", "file_id": "file-fixture"},
        {"type": "input_file", "file_url": "https://example.invalid/fixture"},
    ],
)
def test_remote_or_file_inputs_rejected_even_by_broad_pinned_schema(content):
    policy, wire, request, obs = fixture()
    obs["request_schema"]["properties"]["input"] = {"type": "array"}
    wire["request_schema_sha256"] = digest(obs["request_schema"])
    request["input"][0]["content"] = [content]
    obs["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"store":false,"store":false}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":-Infinity}',
        b"\xff",
        b"{} trailing",
    ],
)
def test_strict_raw_json_not_a_coerced_or_reconstructed_request(raw):
    policy, wire, request, obs = fixture()
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs, raw=raw)


def test_semantic_body_binding_preserves_array_order():
    policy, wire, request, obs = fixture()
    request["input"] = [{"role": "user", "content": "first"}, {"role": "user", "content": "second"}]
    obs["expected_request"] = deepcopy(request)
    request["input"].reverse()
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


def test_bound_request_limit_enforced_before_admission():
    policy, wire, request, obs = fixture()
    wire["max_request_bytes"] = 8
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("runtime_digest", "f" * 64),
        ("execution_policy_sha256", "f" * 64),
        ("schema_dialect", "unqualified"),
        ("max_request_bytes", True),
        ("max_json_depth", True),
        ("extra", True),
    ],
)
def test_wire_contract_is_strict_and_bound(field, value):
    policy, wire, request, obs = fixture()
    wire[field] = value
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


def test_nested_unknown_request_fields_fail_pinned_schema():
    policy, wire, request, obs = fixture()
    request["input"][0]["unexpected"] = "not-in-pinned-schema"
    obs["expected_request"] = deepcopy(request)
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


def test_request_json_depth_is_bounded_by_wire():
    policy, wire, request, obs = fixture()
    wire["max_json_depth"] = 1
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs)


def test_duplicate_field_rejected_in_otherwise_complete_valid_request():
    policy, wire, request, obs = fixture()
    raw = canonical_json(request).replace(b'"store":false', b'"store":false,"store":false')
    with pytest.raises(ValueError):
        invoke(policy, wire, request, obs, raw=raw)
