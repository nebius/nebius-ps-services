"""Synthetic resource predicates; never proof of cgroup or runtime enforcement."""

import copy
from datetime import datetime

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def milliseconds(value):
    """Parse the timezone-qualified timestamps required by the wire schema."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000


def policy_errors(policy):
    """Reject unsafe finite envelopes independently of a controller's decision."""
    errors = set()
    profiles = policy["workload_profiles"]
    if len({p["profile_id"] for p in profiles}) != len(profiles):
        errors.add("RESOURCE_PROFILE_ID")
    if not (
        policy["node_warning_available_bytes"]
        > policy["node_shedding_available_bytes"]
        > policy["node_draining_available_bytes"]
        > 0
    ):
        errors.add("RESOURCE_NODE_ORDER")
    if (
        policy["local_stale_ms"] < policy["local_sample_ms"]
        or policy["node_stale_ms"] < policy["node_sample_ms"]
    ):
        errors.add("RESOURCE_SAMPLE_ORDER")
    response_ms = (
        max(policy["local_stale_ms"], policy["node_stale_ms"])
        + policy["visibility_loss_ms"]
        + policy["decision_latency_ms"]
        + policy["stop_latency_ms"]
    )
    for profile in profiles:
        requests, limits = profile["requests"], profile["limits"]
        if any(requests[key] > limits[key] for key in requests):
            errors.add("RESOURCE_LIMIT_ORDER")
        if requests["memory_bytes"] != limits["memory_bytes"]:
            errors.add("RESOURCE_MEMORY_RESERVATION")
        if any(
            limits[key] <= 0
            for key in ("cpu_millicores", "memory_bytes", "ephemeral_bytes", "pids", "output_bytes")
        ):
            errors.add("RESOURCE_UNBOUNDED")
        watermarks = profile["memory_watermarks"]
        if not (
            watermarks["recovery_percent"]
            < watermarks["warning_percent"]
            < watermarks["shedding_percent"]
            < watermarks["draining_percent"]
        ):
            errors.add("RESOURCE_WATERMARK_ORDER")
        required_millibytes = profile["max_allocation_bytes_per_second"] * response_ms + 1000 * (
            profile["max_uninterruptible_allocation_bytes"] + profile["checkpoint_guard_bytes"]
        )
        if (
            profile["response_reserve_bytes"] < 100 * 1024 * 1024
            or required_millibytes > profile["response_reserve_bytes"] * 1000
            or profile["response_reserve_bytes"] >= limits["memory_bytes"]
        ):
            errors.add("RESOURCE_RESPONSE_RESERVE")
        effective_stop = min(
            limits["memory_bytes"] * watermarks["draining_percent"] // 100,
            limits["memory_bytes"] - profile["response_reserve_bytes"],
        )
        if limits["memory_bytes"] * watermarks["shedding_percent"] // 100 >= effective_stop:
            errors.add("RESOURCE_WATERMARK_ORDER")
        if (
            profile["inode_reserve"] >= limits["storage_inodes"]
            or profile["pid_reserve"] >= limits["pids"]
            or profile["storage_reserve_bytes"] >= limits["ephemeral_bytes"]
            or profile["max_stream_bytes"] > limits["memory_bytes"]
        ):
            errors.add("RESOURCE_RESERVE_RANGE")
    return sorted(errors)


def resource_errors(state):
    """Compare supplied synthetic facts with frozen safety invariants."""
    policy, observation, decision = (state[key] for key in ("policy", "observation", "decision"))
    errors = set(policy_errors(policy))
    now = milliseconds(state["now"])
    age = now - milliseconds(observation["observed_at"])
    stale_ms = policy["node_stale_ms" if observation["scope"] == "node" else "local_stale_ms"]
    if age > stale_ms or age < -policy["max_clock_skew_ms"]:
        errors.add("RESOURCE_OBSERVATION_STALE")
    if any(
        observation[key] != state["expected_" + key]
        for key in (
            "source_id",
            "source_incarnation",
            "scope_uid",
            "resource_binding_id",
            "resource_generation",
        )
    ):
        errors.add("RESOURCE_OBSERVATION_IDENTITY")
    if observation["sequence"] <= state["last_sequence"]:
        errors.add("RESOURCE_OBSERVATION_REPLAY")
    if not state["source_authorized"] or observation["source_kind"] == "workspace_advisory":
        errors.add("RESOURCE_OBSERVATION_AUTHORITY")
    counters = [observation[key] for key in ("usage", "limit", "available")]
    if observation["completeness"] != "complete" or any(value is None for value in counters):
        errors.add("RESOURCE_OBSERVATION_UNKNOWN")
    elif (
        observation["usage"] > observation["limit"]
        or observation["available"] > observation["limit"]
    ):
        errors.add("RESOURCE_OBSERVATION_COUNTER")
    if milliseconds(decision["expires_at"]) <= now:
        errors.add("RESOURCE_DECISION_STALE")
    if (
        decision["policy_digest"] != state["expected_policy_digest"]
        or decision["binding"] != state["current_binding"]
        or decision["resource_generation"] != state["expected_resource_generation"]
    ):
        errors.add("RESOURCE_DECISION_IDENTITY")
    if not state["reservations_live"] or not decision["reservation_ids"]:
        errors.add("RESOURCE_RESERVATION_REQUIRED")
    reservation = state["reservation"]
    if (
        reservation["binding"] != state["current_binding"]
        or reservation["run_id"] != reservation["binding"]["run_id"]
        or reservation["lease_epoch"] != reservation["binding"]["execution_epoch"]
        or reservation["policy_digest"] != decision["policy_digest"]
        or reservation["runtime_binding_id"] != decision["runtime_binding_id"]
    ):
        errors.add("RESOURCE_RESERVATION_BINDING")
    if reservation["consumed"] + reservation["uncertain"] > reservation["reserved"]:
        errors.add("RESOURCE_OVERALLOCATION")
    if state["hook_input_digest"] != state["hook_admitted_input_digest"]:
        errors.add("HOOK_INPUT_CONFLICT")

    pressure = decision["state"]
    allowed = set(decision["allowed_work_classes"])
    if pressure in {"shedding", "draining", "suspended", "unknown"} and allowed & {
        "new_task",
        "model",
        "tool",
    }:
        errors.add("RESOURCE_WORK_CLASS")
    if pressure in {"draining", "suspended"} and "existing_bounded" in allowed:
        errors.add("RESOURCE_WORK_CLASS")
    if pressure in {"normal", "warning"} and not decision["observation_ids"]:
        errors.add("RESOURCE_OBSERVATION_REQUIRED")
    if pressure in {"draining", "unknown"}:
        deadline = decision["stop_deadline"]
        duration = policy["stop_latency_ms" if pressure == "draining" else "visibility_loss_ms"]
        started = milliseconds(
            state["stop_started_at" if pressure == "draining" else "first_visibility_loss_at"]
        )
        if (
            deadline is None
            or milliseconds(deadline) <= now
            or milliseconds(deadline) > started + duration
        ):
            errors.add("RESOURCE_STOP_DEADLINE")
    if state["hook_result_attempt_id"] != state["hook_current_attempt_id"]:
        errors.add("HOOK_RESULT_STALE")
    if state["release_requested"] and (
        state["uncertain"]
        or not (state["quiescence_proven"] or state["not_created_proven"])
        or not state["release_receipt_present"]
    ):
        errors.add("RESOURCE_RELEASE_UNSAFE")
    if state["hook_retry_requested"] and (
        not state["hook_prior_attempt_quiescent"]
        or state["hook_external_outcome"] == "unknown"
        or not state["hook_event_current"]
    ):
        errors.add("HOOK_RETRY_UNSAFE")
    return sorted(errors)


def projection_errors(decision, view):
    """A compact task view must faithfully reflect its authoritative decision."""
    errors = set()
    if (
        any(view[key] != decision[key] for key in ("decision_id", "revision", "state"))
        or set(view["allowed_work_classes"]) != set(decision["allowed_work_classes"])
        or not set(view["reason_codes"]) <= set(decision["reason_codes"])
    ):
        errors.add("RESOURCE_VIEW_MISMATCH")
    return sorted(errors)


def validate_resources(load, domain, check):
    """Check shapes, negative examples and all resource-contract entry points."""
    fixtures = load("fixtures/resources.json")
    for case in fixtures["projection_cases"]:
        view = dict(fixtures["view"], **case["changes"])
        issues = projection_errors(fixtures["decision"], view)
        check(issues == case["errors"], f"Resource projection {case['name']}: {issues}")

    for fixture in fixtures["schemas"]:
        schema = {"$defs": domain["$defs"], "$ref": "#/$defs/" + fixture["definition"]}
        issues = list(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(
                fixture["value"]
            )
        )
        check(
            (not issues) == fixture["valid"],
            f"Resource schema {fixture['name']}: {[issue.message for issue in issues]}",
        )
    for case in fixtures["cases"]:
        state = copy.deepcopy(fixtures["base"])
        for mutation in case["mutations"]:
            parent = state
            for part in mutation["path"][:-1]:
                parent = parent[part]
            parent[mutation["path"][-1]] = mutation["value"]
        issues = resource_errors(state)
        check(issues == case["expected_codes"], f"Resource predicate {case['name']}: {issues}")
    definitions = domain["$defs"]
    check(
        "resource_management" in definitions["DeploymentProfile"]["properties"]["spec"]["required"],
        "Deployment must select an explicit resource policy",
    )
    check(
        {"resource_policy_digest", "resource_reservation_ids"}
        <= set(definitions["TaskLaunch"]["required"]),
        "Task launch resource admission binding",
    )
    check("resource_view" in definitions["TaskContextResult"]["required"], "Context resource view")
    check(
        {"resource_generation", "policy_digest", "creation_intent_id", "release_receipt_id"}
        <= set(definitions["RunResourceReservation"]["required"]),
        "Resource ledger continuity",
    )
    api = load("openapi.json")["paths"]["/internal/v1/resource-observations"]["post"]
    check(
        api["x-owner"] == "controller"
        and api["x-surface"] == "task-control"
        and set(api["x-allowed-callers"]) == {"observability", "controller", "runner"},
        "Resource observation private owner and caller boundary",
    )
    check(
        "RESOURCE-CONTROL" in {p["id"] for p in load("protocols.json")["protocols"]},
        "Resource control protocol registration",
    )
    for fixture in load("fixtures/domain.json")["fixtures"]:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            issues = policy_errors(fixture["value"]["spec"]["resource_management"])
            check(not issues, f"Deployment resource policy {fixture['name']}: {issues}")
