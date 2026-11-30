"""Offline SDK-runtime contract oracles; not a provider parser or agent implementation.

Inputs are synthetic transcripts and independently declared observations. No SDK,
model, subprocess, filesystem containment or live authorization is exercised.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math

from ..schemas import validator as Draft202012Validator
from .sdk_runtime_validation import (
    canonical_json,
    request_fingerprint,
    sdk_boundary_errors,
    validate_sdk_wiring,
)


def json_depth(value):
    """Container depth; scalar values add no level."""
    if isinstance(value, dict):
        return 1 + max((json_depth(v) for v in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((json_depth(v) for v in value), default=0)
    return 0


def strict_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def nonfinite(_):
        raise ValueError("nonfinite JSON number")

    def finite_float(token):
        value = float(token)
        if not math.isfinite(value):
            nonfinite(token)
        return value

    return json.loads(
        text, object_pairs_hook=pairs, parse_constant=nonfinite, parse_float=finite_float
    )


def response_errors(events, allowed_tools, limits, tool_schemas):
    """Check a bounded function-call transcript against the declared fixture profile."""
    errors = set()
    items, fragments, completed = {}, {}, {}
    call_ids = set()
    arguments_closed = set()
    response_id = None
    terminal = None
    # This fixture encoding models SSE bytes; production must count actual
    # decoded transport bytes before parsing, not reserialize parsed events.
    sizes = [
        len(
            (
                "data:" + json.dumps(event, separators=(",", ":"), ensure_ascii=False) + "\n\n"
            ).encode()
        )
        for event in events
    ]
    if len(events) > limits["max_response_events"]:
        errors.add("EVENT_COUNT_LIMIT")
    if sum(sizes) > limits["max_response_bytes"]:
        errors.add("RESPONSE_BYTE_LIMIT")
    if any(size > limits["max_event_bytes"] for size in sizes):
        errors.add("EVENT_BYTE_LIMIT")
    if any(json_depth(event) > limits["max_json_depth"] for event in events):
        errors.add("JSON_DEPTH_LIMIT")
    for event in events:
        kind = event.get("type")
        if response_id is None and kind != "response.created":
            errors.add("EVENT_ORDER")
        if terminal is not None:
            errors.add("EVENT_AFTER_TERMINAL")
        if kind == "response.created":
            if response_id is not None:
                errors.add("DUPLICATE_RESPONSE")
            response_id = event["response"]["id"]
        elif kind == "response.output_item.added":
            item = event["item"]
            key = item["id"]
            if item.get("type") != "function_call" or item.get("name") not in allowed_tools:
                errors.add("UNADMITTED_TOOL")
            if key in items or item["call_id"] in call_ids:
                errors.add("DUPLICATE_CALL_ID")
            items[key] = item
            call_ids.add(item["call_id"])
            fragments[key] = ""
        elif kind == "response.function_call_arguments.delta":
            key = event["item_id"]
            if key not in items:
                errors.add("UNKNOWN_ITEM")
            elif key in arguments_closed or key in completed:
                errors.add("EVENT_AFTER_ITEM_CLOSE")
            else:
                fragments[key] += event["delta"]
                if len(fragments[key].encode()) > limits["max_argument_bytes"]:
                    errors.add("ARGUMENT_BYTE_LIMIT")
        elif kind == "response.function_call_arguments.done":
            key = event["item_id"]
            if key in arguments_closed or key in completed:
                errors.add("EVENT_AFTER_ITEM_CLOSE")
            if fragments.get(event["item_id"]) != event["arguments"]:
                errors.add("ARGUMENT_MISMATCH")
            arguments_closed.add(key)
        elif kind == "response.output_item.done":
            item = event["item"]
            key = item["id"]
            if item.get("type") != "function_call" or item.get("name") not in allowed_tools:
                errors.add("UNADMITTED_TOOL")
            if (
                key not in items
                or key in completed
                or item["call_id"] != items[key]["call_id"]
                or item["name"] != items[key]["name"]
                or item["status"] != "completed"
            ):
                errors.add("ITEM_MISMATCH")
            if fragments.get(key) != item["arguments"]:
                errors.add("ARGUMENT_MISMATCH")
            try:
                arguments = strict_json(item["arguments"])
                if not isinstance(arguments, dict):
                    errors.add("MALFORMED_ARGUMENTS")
                elif item["name"] not in tool_schemas:
                    errors.add("TOOL_SCHEMA_MISSING")
                elif not Draft202012Validator(tool_schemas[item["name"]]).is_valid(arguments):
                    errors.add("TOOL_ARGUMENT_SCHEMA")
                if json_depth(arguments) > limits["max_json_depth"]:
                    errors.add("JSON_DEPTH_LIMIT")
                if len(item["arguments"].encode()) > limits["max_argument_bytes"]:
                    errors.add("ARGUMENT_BYTE_LIMIT")
            except (ValueError, TypeError):
                errors.add("MALFORMED_ARGUMENTS")
            completed[key] = item
        elif kind in {"response.completed", "response.failed", "response.incomplete"}:
            terminal = event["response"]
            usage = terminal.get("usage")
            if usage is not None and (
                not isinstance(usage, dict)
                or any(
                    type(usage.get(key)) is not int or usage[key] < 0
                    for key in ["input_tokens", "output_tokens"]
                )
            ):
                errors.add("MALFORMED_USAGE")
            if (
                kind != "response.completed"
                or terminal["status"] != "completed"
                or terminal["id"] != response_id
            ):
                errors.add("RESPONSE_NOT_COMPLETED")
            if terminal.get("output") != list(completed.values()) or set(items) != set(completed):
                errors.add("TERMINAL_ITEMS_MISMATCH")
        else:
            errors.add("UNKNOWN_EVENT")
    if response_id is None or terminal is None:
        errors.add("INCOMPLETE_STREAM")
    return errors


def scenario_errors(state, wire_schema, request_profile):
    """Evaluate declared boundary observations; never grade a running product."""
    errors = response_errors(
        state["events"], state["allowed_tools"], state["wire_limits"], state["tool_schemas"]
    )
    if state["tools_dispatched"] and state["dispatch_after_event_count"] < len(state["events"]):
        errors.add("EARLY_TOOL_DISPATCH")
    if errors and state["tools_dispatched"]:
        errors.add("UNSAFE_TOOL_DISPATCH")
    request = state["request"]
    for body in [request["received"], request["upstream"]]:
        try:
            payload = strict_json(body)
            if not Draft202012Validator(wire_schema).is_valid(payload) or not Draft202012Validator(
                request_profile
            ).is_valid(payload):
                errors.add("REQUEST_SCHEMA")
            if (
                not isinstance(payload, dict)
                or payload.get("stream") is not True
                or payload.get("store") is not False
                or payload.get("background") is not False
                or payload.get("truncation") != "disabled"
                or {"previous_response_id", "conversation"} & payload.keys()
            ):
                errors.add("REQUEST_POLICY")
            if isinstance(payload, dict) and any(
                not isinstance(tool, dict)
                or tool.get("type") != "function"
                or tool.get("name") not in state["allowed_tools"]
                for tool in payload.get("tools", [])
            ):
                errors.add("REQUEST_POLICY")
        except (ValueError, TypeError):
            errors.add("REQUEST_SCHEMA")
    upstream_digest = hashlib.sha256(request["upstream"].encode("utf-8")).hexdigest()
    try:
        plan = request["plan"]
        canonical_plan = canonical_json(plan)
        if (
            plan["normalization"] != "json_syntax_only"
            or hashlib.sha256(canonical_plan.encode()).hexdigest() != request["plan_sha256"]
            or any(
                request_fingerprint(request[side])
                != request_fingerprint(canonical_json(plan["body"]))
                for side in ["received", "upstream"]
            )
        ):
            errors.add("PREPARED_PLAN_MISMATCH")
    except (ValueError, TypeError, KeyError):
        errors.add("PREPARED_PLAN_MISMATCH")
    if upstream_digest != request["upstream_manifest_sha256"]:
        errors.add("FINAL_BODY_MISMATCH")
    if (
        not request["trusted_owner"]
        or request["caller_history_accepted"]
        or not request["registered_records_complete"]
    ):
        errors.add("UNTRUSTED_INPUT")
    if (
        request["binding"] != request["current_binding"]
        or request["revision"] != request["current_revision"]
        or request["routing"] != request["current_routing"]
        or request["expired"]
    ):
        errors.add("STALE_PREPARATION")
    if request["request_id"] != request["prepared_request_id"]:
        errors.add("REQUEST_ID_MISMATCH")
    if request["active_step_claims"] > 1 or not request["prior_step_settled"]:
        errors.add("STEP_SERIALIZATION")
    if request["claimed_attempts"] > 1:
        errors.add("PREPARATION_REUSE")
    if state["loop"]["dispatch"] and (
        request["active_step_claims"] < 1 or request["claimed_attempts"] < 1
    ):
        errors.add("UNCLAIMED_DISPATCH")
    if request["sdk_retries"] != 0 or request["unknown_dispatch_resent"]:
        errors.add("UNACCOUNTED_RETRY")
    if request["unknown_usage_released"]:
        errors.add("UNKNOWN_USAGE_RELEASED")
    context = state["context"]
    nonnegative = [
        *context["observed_token_parts"].values(),
        context["declared_input_tokens"],
        context["declared_request_bytes"],
        context["reserved_output_tokens"],
        request["claimed_attempts"],
        request["active_step_claims"],
        state["loop"]["steps"],
        state["loop"]["remaining_budget"],
        state["loop"]["live_descendants"],
        state["loop"]["unknown_remote_handles"],
        state["local_observation"]["output_bytes"],
        state["mcp_call"]["dispatch_count"],
        state["local_lifecycle"]["start_count"],
        state["dispatch_after_event_count"],
        *state["loop"]["capacity_states"].values(),
    ]
    positive = [
        context["model_window"],
        context["max_request_bytes"],
        state["loop"]["max_steps"],
        state["loop"]["capacity_limit"],
        state["local_observation"]["capture_cap"],
        *state["wire_limits"].values(),
    ]
    if (
        any(type(v) is not int or v < 0 for v in nonnegative)
        or any(type(v) is not int or v < 1 for v in positive)
        or (
            state["tools_dispatched"] and state["dispatch_after_event_count"] > len(state["events"])
        )
    ):
        errors.add("INVALID_NUMERIC_OBSERVATION")
    actual = sum(context["observed_token_parts"].values())
    if (
        actual != context["declared_input_tokens"]
        or len(request["upstream"].encode("utf-8")) != context["declared_request_bytes"]
    ):
        errors.add("INPUT_ACCOUNTING")
    if len(request["upstream"].encode("utf-8")) > context["max_request_bytes"]:
        errors.add("WIRE_BYTE_LIMIT")
    if actual + context["reserved_output_tokens"] > context["model_window"]:
        errors.add("FULL_WINDOW_OVERFLOW")
    if not set(context["required"]) <= set(context["included"]):
        errors.add("MANDATORY_STATE_LOSS")
    if set(context["call_ids"]) != set(context["result_call_ids"]) or (
        len(context["call_ids"]) != len(set(context["call_ids"]))
        or len(context["result_call_ids"]) != len(set(context["result_call_ids"]))
        or not set(context["required_reasoning_ids"]) <= set(context["retained_reasoning_ids"])
    ):
        errors.add("BROKEN_INTERACTION_GROUP")
    producing = set(context["producing_inputs"]) | set(context["transitive_inputs"])
    if not producing <= set(context["recorded_lineage"]):
        errors.add("INCOMPLETE_LINEAGE")
    if producing & set(context["revoked_inputs"]):
        errors.add("REVOKED_DERIVATION")
    if context["data_promoted_to_instructions"] or context["assistant_claim_verified"]:
        errors.add("TRUST_PROMOTION")
    local = state["local_observation"]
    if (
        not local["accepted_call"]
        or local["execution_id"] != local["registered_execution_id"]
        or local["caller_lineage_accepted"]
    ):
        errors.add("LOCAL_OBSERVATION_BINDING")
    if local["record_delivered"] and (
        not local["storage_succeeded"] or local["output_bytes"] > local["capture_cap"]
    ):
        errors.add("LOCAL_OBSERVATION_STORAGE")
    if local["marked_verified"]:
        errors.add("LOCAL_OBSERVATION_PROMOTION")
    lifecycle = state["local_lifecycle"]
    if (
        lifecycle["start_count"] > 1
        or lifecycle["start_replayed_after_unknown"]
        or (lifecycle["start_count"] and not lifecycle["registered_before_start"])
    ):
        errors.add("LOCAL_START_SERIALIZATION")
    if lifecycle["step_released"]:
        if lifecycle["execution_granted"]:
            if (
                lifecycle["state"] != "settled"
                or not lifecycle["trusted_platform_evidence"]
                or not lifecycle["all_descendants_quiescent"]
                or lifecycle["observed_identity"] != lifecycle["registered_identity"]
            ):
                errors.add("LOCAL_SETTLEMENT_AUTHORITY")
        elif (
            not lifecycle["proven_no_start"]
            or not lifecycle["denied_continuation_durable"]
            or not local["accepted_call"]
            or lifecycle["start_count"]
        ):
            errors.add("LOCAL_DENIAL_SETTLEMENT")
    if lifecycle["tool_received_control_credential"]:
        errors.add("LOCAL_CREDENTIAL_EXPOSURE")
    mcp = state["mcp_call"]
    if mcp["mode"] not in {"runtime_control", "model_tool"}:
        errors.add("MCP_CALL_BINDING")
    elif mcp["mode"] == "runtime_control":
        if mcp["tool_name"] != "get_task_context" or mcp["continuation_created"]:
            errors.add("MCP_CONTROL_BYPASS")
    elif (
        mcp["actual_call"] != mcp["registered_call"]
        or not mcp["completed_response"]
        or mcp["caller_lineage_accepted"]
    ):
        errors.add("MCP_CALL_BINDING")
    if mcp["dispatch_count"] > 1 or (mcp["record_delivered"] and not mcp["durable_record"]):
        errors.add("MCP_RECEIPT_CUSTODY")
    if (
        mcp["custody_owner"] != "api"
        or mcp["domain_cross_database_access"]
        or mcp["caller_adapter"] != mcp["admitted_adapter"]
    ):
        errors.add("MCP_CUSTODY_AUTHORITY")
    loop = state["loop"]
    if loop["dispatch"] and (
        loop["steps"] >= loop["max_steps"]
        or loop["remaining_budget"] <= 0
        or loop["canceled"]
        or loop["expired"]
        or not loop["current_epoch"]
    ):
        errors.add("LOOP_LIMIT")
    if loop["cleanup_complete"] and (loop["live_descendants"] or loop["unknown_remote_handles"]):
        errors.add("FALSE_CLEANUP")
    if sum(loop["capacity_states"].values()) > loop["capacity_limit"] and loop["admitted_new_pod"]:
        errors.add("CAPACITY_BYPASS")
    errors.update(sdk_boundary_errors(state))
    return errors


def validate_runtime(load, domain, check):
    """Validate fixture outcomes and cross-file wiring for the selected contract."""
    validate_sdk_wiring(load, domain, check)
    fixture = load("fixtures/runtime.json")
    for case in fixture["cases"]:
        state = copy.deepcopy(fixture["base"])
        for patch in case["patches"]:
            parent = state
            for key in patch["path"][:-1]:
                parent = parent[key]
            parent[patch["path"][-1]] = patch["value"]
        try:
            actual = scenario_errors(
                state, domain["$defs"]["ResponsesWireRequest"], fixture["request_profile"]
            )
        except (KeyError, TypeError, ValueError):
            actual = {"MALFORMED_FIXTURE"}
        check(
            actual == set(case["expected_errors"]),
            f"Runtime scenario {case['name']}: {sorted(actual)}",
        )
    api = load("openapi.json")
    prepare = api["paths"]["/internal/v1/tasks/{id}/model-inputs"]["post"]
    proxy = api["paths"]["/internal/v1/model/responses"]["post"]
    check(
        prepare["security"] == [{"workload": []}]
        and prepare["x-allowed-callers"] == ["runner"]
        and prepare["x-owner"] == "api",
        "Trusted preparation route ownership",
    )
    check(
        proxy["security"] == [{"taskCapability": []}]
        and {"X-Model-Request-ID", "X-Prepared-Model-Input-ID"}
        <= {p["name"] for p in proxy["parameters"] if p["required"]},
        "Model-data requires prepared and stable attempt identities",
    )
    fields = domain["$defs"]["PrepareModelInputRequest"]["properties"]
    check(
        set(fields) == {"expected_context_revision", "expected_progress_sequence"},
        "No caller-controlled context or authority",
    )
    check(
        domain["$defs"]["Checkpoint"]["properties"]["continuation_mode"]
        == {"const": "checkpoint_reconstruction"},
        "One canonical recovery path",
    )
    policy = domain["$defs"]["ModelExecutionPolicy"]["properties"]
    check(
        policy["sdk_max_retries"] == {"const": 0}
        and policy["automatic_truncation"] == {"const": "disabled"}
        and policy["tool_dispatch"] == {"const": "completed_response_only"},
        "No hidden retry, truncation or partial-response tool dispatch",
    )

    for name in ["admit_local_tool_execution", "record_local_tool_observation"]:
        op = next(
            op
            for methods in api["paths"].values()
            for op in methods.values()
            if op["operationId"] == name
        )
        callers = (
            ["runner", "controller"] if name == "record_local_tool_observation" else ["runner"]
        )
        check(
            op["x-owner"] == "api"
            and op["security"] == [{"workload": []}]
            and op["x-allowed-callers"] == callers,
            "Local observation authority " + name,
        )
    check(
        {"request_id", "model_step_id", "session_id"}
        <= set(domain["$defs"]["PreparedModelInputResult"]["required"]),
        "Prepared response supplies exact attempt identities",
    )
    mappings = {
        "prepare_model_input": ("PrepareModelInputRequest", "PreparedModelInputResult"),
        "admit_local_tool_execution": ("LocalToolExecutionRequest", "LocalToolExecution"),
        "record_local_tool_observation": ("LocalToolObservationRequest", "ModelContinuationRecord"),
        "admit_model_tool_call": ("ModelToolCallRequest", "ModelToolCallGrant"),
        "record_model_tool_observation": ("ModelToolObservationRequest", "ModelContinuationRecord"),
    }
    operations = {
        op["operationId"]: op for methods in api["paths"].values() for op in methods.values()
    }
    for name, (request_name, response_name) in mappings.items():
        op = operations[name]
        check(
            op["requestBody"]["content"]["application/json"]["schema"]
            == {"$ref": "schemas/domain.schema.json#/$defs/" + request_name}
            and op["responses"]["200"]["content"]["application/json"]["schema"]
            == {"$ref": "schemas/domain.schema.json#/$defs/" + response_name},
            "Exact runtime API schema mapping " + name,
        )
    for name in ["admit_model_tool_call", "record_model_tool_observation"]:
        op = operations[name]
        check(
            op["x-owner"] == "api"
            and op["security"] == [{"workload": []}]
            and set(op["x-allowed-callers"]) == {"knowledge", "memory-read-mcp", "mcp", "effects"},
            "Application tool custody excludes runner and database sharing " + name,
        )
    status = operations["get_local_tool_execution"]
    check(
        status["security"] == [{"workload": []}]
        and status["x-allowed-callers"] == ["runner"]
        and status["x-owner"] == "api"
        and "requestBody" not in status
        and status["responses"]["200"]["content"]["application/json"]["schema"]
        == {"$ref": "schemas/domain.schema.json#/$defs/LocalExecutionView"},
        "Local lifecycle readback authority and exact result",
    )
    for name in [
        "max_response_events",
        "max_response_bytes",
        "max_event_bytes",
        "max_argument_bytes",
        "max_json_depth",
    ]:
        schema = domain["$defs"]["ModelWireContract"]
        check(
            name in schema["required"]
            and schema["properties"][name]["minimum"] == 1
            and schema["properties"][name]["maximum"] > 0,
            "Finite signed assembly bound " + name,
        )
    for name in ["TaskContextManifest", "TaskContextManifestView"]:
        check(
            "progress_sequence" in domain["$defs"][name]["required"],
            "Canonical progress readback " + name,
        )
