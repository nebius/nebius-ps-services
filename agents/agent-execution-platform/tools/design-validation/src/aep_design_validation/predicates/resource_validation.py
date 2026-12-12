"""Synthetic resource predicates; never proof of cgroup or runtime enforcement."""

import copy
import hashlib
import json
from datetime import datetime

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator

MAX_INTEGER = 9007199254740991


def _exact_wire(value):
    """Require exact JSON scalar classes and finite safe-integer numeric values."""
    if value is None or type(value) is bool:
        return True
    if type(value) is int:
        return -MAX_INTEGER <= value <= MAX_INTEGER
    if type(value) is str:
        value.encode("utf-8", errors="strict")
        return "\x00" not in value
    if type(value) is list:
        return all(_exact_wire(item) for item in value)
    if type(value) is dict:
        return all(
            type(key) is str and _exact_wire(key) and _exact_wire(item)
            for key, item in value.items()
        )
    return False


def _schema_valid(value, definition, domain):
    """Use the supplied current closed schema; never read files or import product logic."""
    try:
        if not _exact_wire(value):
            return False
        schema = {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition}
        return Draft202012Validator(schema, format_checker=FormatChecker()).is_valid(value)
    except (UnicodeError, RecursionError):
        return False


def _qualification_errors(policy):
    """Check signed declaration identity and references, not its authentication."""
    errors = set()
    qualification = policy["platform_qualification"]
    # All closed declaration keys are ASCII and all numbers are exact safe ints.
    # This independent serialization has the canonical JSON representation of
    # those values; arrays retain their original order. No product hasher is used.
    encoded = json.dumps(
        qualification, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()
    if hashlib.sha256(encoded).hexdigest() != policy["platform_profile_digest"]:
        errors.add("RESOURCE_PLATFORM_DIGEST")
    groups = (
        ("metric_slots", "slot_id"),
        ("pressure_conditions", "condition_id"),
        ("bound_methods", "method_id"),
        ("evidence_refs", "evidence_id"),
    )
    for collection, key in groups:
        rows = qualification[collection]
        if len({row[key] for row in rows}) != len(rows):
            errors.add("RESOURCE_QUALIFICATION_ID")
    methods = {row["method_id"]: row for row in qualification["bound_methods"]}
    evidence_ids = {row["evidence_id"] for row in qualification["evidence_refs"]}
    for method in methods.values():
        if not set(method["evidence_ids"]) <= evidence_ids:
            errors.add("RESOURCE_QUALIFICATION_REFERENCE")
    for slot in qualification["metric_slots"]:
        method = methods.get(slot["bound_method_id"])
        if (
            method is None
            or method["kind"] not in {"complete_extrema", "qualified_growth_bound"}
            or (
                slot["metric"] in {"cpu_throttled_basis_points", "control_latency_ms"}
                and method["kind"] != "complete_extrema"
            )
        ):
            errors.add("RESOURCE_QUALIFICATION_REFERENCE")
    for condition in qualification["pressure_conditions"]:
        method = methods.get(condition["bound_method_id"])
        if method is None or method["kind"] != "complete_condition_history":
            errors.add("RESOURCE_QUALIFICATION_REFERENCE")
    return errors


def _recovery_errors(profile, policy):
    """Check abstract signed rule coverage; actual UID expansion is a later owner gate."""
    errors = set()
    recovery = profile["recovery"]
    rules = recovery["metric_rules"]
    qualification = policy["platform_qualification"]
    slots = {row["slot_id"]: row for row in qualification["metric_slots"]}
    conditions = {row["condition_id"] for row in qualification["pressure_conditions"]}
    rule_ids = {row["rule_id"] for row in rules}
    keys = {(row["signal_slot"], row["scope"], row["metric"]) for row in rules}
    if len(rule_ids) != len(rules) or len(keys) != len(rules):
        errors.add("RESOURCE_RECOVERY_RULE")
    if {row["signal_slot"] for row in rules} != set(slots) or set(
        recovery["required_pressure_conditions"]
    ) != conditions:
        errors.add("RESOURCE_RECOVERY_COVERAGE")
    for rule in rules:
        slot = slots.get(rule["signal_slot"])
        if slot is None or any(rule[key] != slot[key] for key in ("scope", "metric")):
            errors.add("RESOURCE_RECOVERY_RULE")
            continue
        metric, threshold = rule["metric"], rule["threshold"]
        if metric == "memory_bytes" and rule["scope"] == "node":
            valid = threshold > policy["node_warning_available_bytes"]
        elif metric in {"storage_bytes", "storage_inodes", "pids"}:
            reserve, capacity = {
                "storage_bytes": ("storage_reserve_bytes", "ephemeral_bytes"),
                "storage_inodes": ("inode_reserve", "storage_inodes"),
                "pids": ("pid_reserve", "pids"),
            }[metric]
            valid = threshold > profile[reserve]
            if rule["scope"] == "container":
                valid = valid and threshold < profile["limits"][capacity]
        elif metric == "cpu_throttled_basis_points":
            valid = threshold < profile["cpu_throttled_shedding_basis_points"]
        elif metric == "control_latency_ms":
            valid = threshold < profile["control_latency_draining_ms"]
        else:
            valid = True  # Schema fixed memory_recovery/null for container/ancestor.
        if not valid:
            errors.add("RESOURCE_RECOVERY_THRESHOLD")
    return errors


def _metric_values_valid(proof, observation):
    """Check intrinsic bounds only; a supplied limit is not qualified capacity.

    Method qualification and growth-bound arithmetic need the signed declaration,
    which this batch does not carry. Optional endpoints remain optional here and
    never replace interval extrema. In particular, node available memory has no
    inferred limit, including when its original point observation supplies one.
    """
    metric, scope = observation["metric"], observation["scope"]
    if metric == "memory_bytes":
        if scope not in {"container", "ancestor", "node"}:
            return False
        usage = bounded = scope in {"container", "ancestor"}
    elif metric in {"storage_bytes", "storage_inodes", "pids"}:
        usage, bounded = False, True
    else:  # The closed schema leaves only CPU throttling and control latency.
        usage, bounded = True, False
    required, absent = ("max_usage", "min_available") if usage else ("min_available", "max_usage")
    if proof[required] is None or proof[absent] is not None:
        return False
    limit = proof["effective_limit"]
    if bounded:
        if limit is None:
            return False
    elif limit is not None:
        return False
    if metric == "cpu_throttled_basis_points":
        limit = 10000
    return limit is None or all(
        proof[key] is None or proof[key] <= limit
        for key in (required, "initial_value", "terminal_value")
    )


def batch_errors(batch, domain):
    """Proof arrays bind original batch observations; these checks do not qualify evidence."""
    if not _schema_valid(batch, "ResourceObservationBatch", domain):
        return ["RESOURCE_COVERAGE_SCHEMA"]
    errors = set()
    observations = {row["observation_id"]: row for row in batch["observations"]}
    observation_ids = set(observations)
    metrics, conditions = batch["metric_coverage"], batch["condition_coverage"]
    if (
        len(observation_ids) != len(batch["observations"])
        or len({row["observation_id"] for row in metrics}) != len(metrics)
        or len({(row["observation_id"], row["condition_id"]) for row in conditions})
        != len(conditions)
    ):
        errors.add("RESOURCE_COVERAGE_IDENTITY")
    for proof in metrics + conditions:
        if proof["observation_id"] not in observation_ids:
            errors.add("RESOURCE_COVERAGE_IDENTITY")
        if proof["source_start_ms"] >= proof["source_end_ms"]:
            errors.add("RESOURCE_COVERAGE_INTERVAL")
    for proof in metrics:
        observation = observations.get(proof["observation_id"])
        if observation is not None and not _metric_values_valid(proof, observation):
            errors.add("RESOURCE_COVERAGE_VALUE")
    for proof in conditions:
        if proof["status"] == "clear" and (
            not proof["coverage_complete"]
            or proof["initial_counter"] is None
            or proof["initial_counter"] != proof["terminal_counter"]
        ):
            errors.add("RESOURCE_COVERAGE_COUNTER")
    return sorted(errors)


def milliseconds(value):
    """Parse the timezone-qualified timestamps required by the wire schema."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000


def policy_errors(policy, domain):
    """Reject unsafe finite envelopes independently of a controller's decision."""
    if not _schema_valid(policy, "ResourceManagementPolicy", domain):
        return ["RESOURCE_POLICY_SCHEMA"]
    if (
        type(policy["memory_request_equals_limit"]) is not bool
        or type(policy["unknown_reservations_held"]) is not bool
    ):
        return ["RESOURCE_POLICY_SCHEMA"]
    if len(json.dumps(policy, ensure_ascii=False, separators=(",", ":")).encode()) > 1024 * 1024:
        return ["RESOURCE_POLICY_SCHEMA"]
    errors = _qualification_errors(policy)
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
        growth = profile["max_allocation_bytes_per_second"] * response_ms
        required_reserve = (
            (growth + 999) // 1000
            + profile["max_uninterruptible_allocation_bytes"]
            + profile["checkpoint_guard_bytes"]
        )
        if (
            required_reserve > MAX_INTEGER
            or required_reserve > profile["response_reserve_bytes"]
            or profile["response_reserve_bytes"] >= limits["memory_bytes"]
        ):
            errors.add("RESOURCE_RESPONSE_RESERVE")
        boundaries = [
            (limits["memory_bytes"] * watermarks[key] + 99) // 100
            for key in (
                "recovery_percent",
                "warning_percent",
                "shedding_percent",
                "draining_percent",
            )
        ]
        effective_stop = min(
            boundaries[-1],
            limits["memory_bytes"] - profile["response_reserve_bytes"],
        )
        if not 0 < boundaries[0] < boundaries[1] < boundaries[2] < effective_stop:
            errors.add("RESOURCE_WATERMARK_ORDER")
        if (
            profile["inode_reserve"] >= limits["storage_inodes"]
            or profile["pid_reserve"] >= limits["pids"]
            or profile["storage_reserve_bytes"] >= limits["ephemeral_bytes"]
            or profile["max_stream_bytes"] > limits["memory_bytes"]
        ):
            errors.add("RESOURCE_RESERVE_RANGE")
        errors.update(_recovery_errors(profile, policy))
    return sorted(errors)


def resource_errors(state, domain):
    """Compare supplied synthetic facts with frozen safety invariants."""
    policy, observation, decision = (state[key] for key in ("policy", "observation", "decision"))
    errors = set(policy_errors(policy, domain))
    if "RESOURCE_POLICY_SCHEMA" in errors:
        return sorted(errors)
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
        issues = not _schema_valid(fixture["value"], fixture["definition"], domain)
        check(
            (not issues) == fixture["valid"],
            f"Resource schema {fixture['name']}: invalid={issues}",
        )
        if fixture["valid"] and fixture["definition"] == "ResourceObservationBatch":
            check(
                not batch_errors(fixture["value"], domain),
                f"Resource proof joins {fixture['name']}",
            )
    for case in fixtures["cases"]:
        state = copy.deepcopy(fixtures["base"])
        for mutation in case["mutations"]:
            parent = state
            for part in mutation["path"][:-1]:
                parent = parent[part]
            parent[mutation["path"][-1]] = mutation["value"]
        issues = resource_errors(state, domain)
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
            issues = policy_errors(fixture["value"]["spec"]["resource_management"], domain)
            check(not issues, f"Deployment resource policy {fixture['name']}: {issues}")
