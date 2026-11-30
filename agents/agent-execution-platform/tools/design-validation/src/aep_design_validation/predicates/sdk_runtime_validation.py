"""Offline SDK boundary observations; does not execute SDK, containers or models."""

from __future__ import annotations

import json


def canonical_json(value):
    """Preserve JSON value types and array order; normalize only JSON syntax."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def request_fingerprint(text):
    """Compare syntax-only equivalence without normalizing numeric spellings."""

    class Number(str):
        pass

    def tagged(value):
        if isinstance(value, Number):
            return ["number", str(value)]
        if isinstance(value, dict):
            return ["object", [[key, tagged(value[key])] for key in sorted(value)]]
        if isinstance(value, list):
            return ["array", [tagged(item) for item in value]]
        return [type(value).__name__, value]

    # strict_json and the profile schema run before this comparison; this
    # fingerprint does not replace duplicate-key or complete wire validation.
    return tagged(json.loads(text, parse_int=Number, parse_float=Number))


def sdk_boundary_errors(state):
    """Check independently declared lease, SDK and workspace observations."""
    errors = set()
    sdk, owner, workspace = (state[key] for key in ["sdk", "coordinator", "sandbox"])
    disabled = {
        "compaction",
        "summaries",
        "notebook_memory",
        "automatic_skills",
        "image_output",
        "handoffs",
        "nested_agents",
        "hosted_tools",
        "tracing_export",
    }
    if (
        sdk["entrypoint"] != "Runner.run_streamed"
        or sdk["model_wrapper"] != "public_Model"
        or sdk["history"] != "application_explicit"
        or sdk["paid_retries"] != 0
        or sdk["capabilities"] != ["Filesystem", "Shell"]
        or set(sdk["disabled_features"]) != disabled
    ):
        errors.add("SDK_PROFILE")
    if (
        type(sdk["max_turns"]) is not int
        or not 1 <= sdk["max_turns"] <= 128
        or type(sdk["turns"]) is not int
        or not 0 <= sdk["turns"] < sdk["max_turns"]
    ):
        errors.add("SDK_TURN_LIMIT")
    if not sdk["instruction_closure_current"] or not sdk["tool_closure_current"]:
        errors.add("SDK_CLOSURE")
    if sdk["failure_error_function"] != "none" or sdk["timeout_behavior"] != "raise_exception":
        errors.add("SDK_ERROR_POLICY")
    if sdk["tool_result_delivered"] and not all(
        sdk[key] for key in ["controller_outcome_checked", "tool_observation_persisted"]
    ):
        errors.add("SDK_RESULT_CUSTODY")
    if sdk["tool_outcome_unknown"] and (
        workspace["next_model_turn"] or sdk["tool_result_delivered"]
    ):
        errors.add("SDK_UNKNOWN_OUTCOME")
    if sdk["approval_state_restored_after_loss"] or not sdk["same_epoch_run_state"]:
        errors.add("SDK_STATE_AUTHORITY")
    if sdk["resumed"] and (
        set(sdk["dispositions"]) != set(sdk["current_call_ids"])
        or len(set(sdk["current_call_ids"])) != len(sdk["current_call_ids"])
        or any(v not in {"approved", "denied"} for v in sdk["dispositions"].values())
    ):
        errors.add("SDK_BATCH_DISPOSITION")
    if (
        owner["owner"] != owner["current_owner"]
        or owner["live_owners"] != 1
        or owner["lease_expired"]
    ):
        errors.add("COORDINATOR_LEASE")
    if owner["credential_tenant"] != owner["task_tenant"]:
        errors.add("COORDINATOR_TENANT")
    if owner["recovered"] and not all(
        owner[key]
        for key in ["old_owner_fenced", "outcomes_reconciled", "checkpoint_reconstructed"]
    ):
        errors.add("COORDINATOR_RECOVERY")
    counts = owner["sessions_per_instance"]
    valid_counts = (
        isinstance(counts, list)
        and all(type(n) is int and n >= 0 for n in counts)
        and type(owner["global_sessions"]) is int
        and owner["global_sessions"] >= 0
        and all(
            type(owner[k]) is int and owner[k] > 0 for k in ["global_limit", "per_instance_limit"]
        )
    )
    if not valid_counts or sum(counts) != owner["global_sessions"]:
        errors.add("COORDINATOR_CAPACITY_ACCOUNTING")
    if (
        valid_counts
        and owner["new_session_admitted"]
        and (
            owner["global_sessions"] > owner["global_limit"]
            or any(n > owner["per_instance_limit"] for n in owner["sessions_per_instance"])
        )
    ):
        errors.add("COORDINATOR_CAPACITY")
    if workspace["identity"] != workspace["current_identity"]:
        errors.add("SANDBOX_IDENTITY")
    if workspace["credential_present"]:
        errors.add("SANDBOX_CREDENTIAL")
    launch = workspace["origin_kind"] == "launch"
    if (
        workspace["origin_kind"] not in {"execution", "launch"}
        or not workspace["phase_admitted"]
        or not workspace["helper_matches_derivation"]
        or workspace["capability_digest"] != workspace["current_capability_digest"]
        or workspace["origin_id"] != workspace["current_origin_id"]
        or (launch and not workspace["launch_purpose_valid"])
        or (workspace["operation_kind"] == "materialize" and not launch)
    ):
        errors.add("SANDBOX_PHASE_AUTHORITY")
    if not workspace["inside_workspace"]:
        errors.add("SANDBOX_PATH_ESCAPE")
    if workspace["expected_revision"] != workspace["current_revision"]:
        errors.add("SANDBOX_STALE_REVISION")
    if workspace["operation_kind"] == "exec" and (
        not workspace["exec_exclusive"]
        or (workspace["next_model_turn"] and not workspace["exec_revision_reconciled"])
    ):
        errors.add("SANDBOX_EXEC_WRITE_FENCE")
    if workspace["dispatch_count"] > 1 or workspace["replayed_unknown"]:
        errors.add("SANDBOX_DUPLICATE")
    if workspace["pty"] or workspace["write_stdin_exposed"]:
        errors.add("SANDBOX_INTERACTIVE")
    if not workspace["shell_policy_fixed"] or not workspace["deadline_enforced"]:
        errors.add("SANDBOX_SHELL_POLICY")
    if workspace["next_model_turn"] and not workspace["all_processes_quiescent"]:
        errors.add("SANDBOX_NOT_QUIESCENT")
    if workspace["next_model_turn"] and not workspace["parent_sealed"]:
        errors.add("SANDBOX_PARENT_OPEN")
    if workspace["parent_sealed"] and workspace["new_phase_admitted"]:
        errors.add("SANDBOX_PARENT_CLOSED")
    if workspace["output_delivered"] and (
        workspace["output_bytes"] > workspace["capture_cap"] or not workspace["storage_succeeded"]
    ):
        errors.add("SANDBOX_OUTPUT_CUSTODY")
    if (
        workspace["decoded_patch"].encode() != workspace["callback_patch"].encode()
        or workspace["patch_transport"] != "function_json_patch_string"
    ):
        errors.add("SDK_PATCH_TRANSPORT")
    states = workspace["workspace_states"]
    valid_states = (
        isinstance(states, dict)
        and set(states) == {"allocated", "running", "draining", "unknown"}
        and all(type(n) is int and n >= 0 for n in states.values())
        and type(workspace["workspace_limit"]) is int
        and workspace["workspace_limit"] > 0
    )
    if not valid_states:
        errors.add("SANDBOX_CAPACITY_ACCOUNTING")
    if (
        valid_states
        and workspace["new_workspace_admitted"]
        and sum(states.values()) > workspace["workspace_limit"]
    ):
        errors.add("SANDBOX_CAPACITY")
    return errors


def validate_sdk_wiring(load, domain, check):
    """Assert selected integration and identity contracts remain closed and wired."""
    definitions = domain["$defs"]
    for left, right, equal in [
        ('{"n":1}', '{"n":1.0}', False),
        ('{"n":1.0}', '{"n":1e0}', False),
        ('{"n":1.0}', '{"n":1.0000000000000001}', False),
        ('{"n":1}', '{"n":true}', False),
        ('{"a":"a","n":1}', '{"n":1, "a":"\\u0061"}', True),
    ]:
        check(
            (request_fingerprint(left) == request_fingerprint(right)) == equal,
            "JSON syntax-only equivalence " + left + " / " + right,
        )
    for name in [
        "PreparedModelInput",
        "PreparedModelInputResult",
        "Heartbeat",
        "Checkpoint",
        "LocalToolExecution",
        "LocalExecutionLifecycle",
    ]:
        fields = definitions[name]["properties"]
        check(
            "coordinator" in definitions[name]["required"] and "pod_uid" not in fields,
            "Separate coordinator identity " + name,
        )
    result = definitions["PreparedModelInputResult"]
    check(
        {"plan", "plan_sha256"} <= set(result["required"])
        and "request_json_utf8" not in result["properties"],
        "Prepared plan replaces raw-byte transport",
    )
    check(
        "ModelDispatchEvidence" in definitions
        and {"received_sha256", "upstream_sha256", "plan_sha256"}
        <= set(definitions["ModelDispatchEvidence"]["required"]),
        "Dispatch evidence is separate from plan",
    )
    policy = definitions["SDKRuntimePolicy"]
    check(
        policy["additionalProperties"] is False
        and set(policy["required"]) == set(policy["properties"]),
        "Closed SDK policy",
    )
    for name in [
        "compaction",
        "summaries",
        "notebook_memory",
        "automatic_skills",
        "image_output",
        "handoffs",
        "nested_agents",
        "hosted_tools",
        "tracing_export",
    ]:
        check(policy["properties"][name] == {"const": "disabled"}, "SDK baseline disables " + name)
    api = load("openapi.json")
    base = "/internal/v1/tasks/{id}/workspaces/{workspace_id}/operations"
    for path, method, operation in [
        (base, "post", "submit_sandbox_operation"),
        (base + "/{operation_id}", "get", "get_sandbox_operation"),
    ]:
        op = api["paths"][path][method]
        check(
            op["operationId"] == operation
            and op["x-owner"] == "controller"
            and op["x-allowed-callers"] == ["runner"]
            and op["security"] == [{"workload": []}]
            and op["x-surface"] == "task-control",
            "Workspace API authority " + operation,
        )
        check(
            op["responses"]["200"]["content"]["application/json"]["schema"]
            == {"$ref": "schemas/domain.schema.json#/$defs/SandboxOperationReceipt"},
            "Workspace API result " + operation,
        )
    check(
        api["paths"][base]["post"]["requestBody"]["content"]["application/json"]["schema"]
        == {"$ref": "schemas/domain.schema.json#/$defs/SandboxOperationRequest"},
        "Workspace API exact request",
    )
    check(
        definitions["PatchToolInput"]["additionalProperties"] is False
        and set(definitions["PatchToolInput"]["properties"]) == {"patch"},
        "JSON-only patch façade",
    )
