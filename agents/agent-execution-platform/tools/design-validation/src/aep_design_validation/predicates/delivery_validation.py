"""Delivery and lifecycle synthetic predicates."""

from datetime import datetime


def implementation_errors(catalog, acceptance, component_keys):
    """Check delivery ownership and scoped exits; never grade runtime evidence."""
    errors = set()
    packages = catalog.get("packages", [])
    test_ids = {test["id"] for test in acceptance}
    package_ids = [package["id"] for package in packages]
    if catalog.get("schema_version") != 2 or not catalog.get("evidence_policy"):
        errors.add("DELIVERY_CONTRACT")
    if len(set(package_ids)) != len(package_ids):
        errors.add("DELIVERY_PACKAGE_DUPLICATE")
    completed, assigned, check_ids = set(), set(), set()
    for package in packages:
        if not set(package["depends_on"]) <= completed:
            errors.add("DELIVERY_ORDER")
        if not set(package["components"]) <= component_keys:
            errors.add("DELIVERY_COMPONENT")
        if "completion_evidence" in package:
            errors.add("DELIVERY_LEGACY_COMPLETION")
        obligations = package.get("conformance_obligations", [])
        if len(obligations) != len(set(obligations)) or assigned & set(obligations):
            errors.add("DELIVERY_OWNER_DUPLICATE")
        if not set(obligations) <= test_ids:
            errors.add("DELIVERY_UNKNOWN_ACCEPTANCE")
        assigned.update(obligations)
        checks = package.get("completion_checks", [])
        if not checks:
            errors.add("DELIVERY_EXIT_MISSING")
        for criterion in checks:
            if criterion["id"] in check_ids or not criterion["id"].startswith(package["id"] + "-C"):
                errors.add("DELIVERY_EXIT_ID")
            check_ids.add(criterion["id"])
            refs = set(criterion["acceptance_ids"])
            if not refs or not refs <= test_ids:
                errors.add("DELIVERY_EXIT_ACCEPTANCE")
            if not refs <= assigned:
                errors.add("DELIVERY_FUTURE_OWNER")
            if not criterion.get("required_evidence", "").strip():
                errors.add("DELIVERY_EXIT_EVIDENCE")
        completed.add(package["id"])
    if test_ids - assigned:
        errors.add("DELIVERY_UNOWNED_ACCEPTANCE")
    gate = catalog.get("release_gate", {})
    profiles = {
        "baseline",
        "self_hosted",
        "enabled-cache-class",
        "enabled-public-web",
        "enabled-public-web-research",
        "enabled-native-build",
        "enabled-native-messages",
        "enabled-typed-scoring",
        "nebius-managed-observability",
        "enabled-nebius-workload-identity",
    }
    if (
        gate.get("package_id") != "W-08"
        or not package_ids
        or package_ids[-1] != "W-08"
        or gate.get("catalog") != "acceptance.json"
        or gate.get("selection") != "all_applicable"
        or gate.get("unknown_applicability") != "reject"
        or set(gate.get("applicability", {})) != profiles
        or not gate.get("passing_evidence")
    ):
        errors.add("DELIVERY_RELEASE_CLOSURE")
    conditional = {
        "OBS-13": "self_hosted",
        "OBS-14": "self_hosted",
        "R-P1": "enabled-cache-class",
        "R-P2": "enabled-cache-class",
        **{f"PW-{n:02}": "enabled-public-web" for n in range(5, 10)},
        **{f"PW-{n:02}": "enabled-public-web-research" for n in range(10, 15)},
    }
    conditional.update(
        {
            **{f"WI-{n:02}": "enabled-nebius-workload-identity" for n in [2, 3, 4, 6, 7, 8, 9, 10]},
            **{f"NBUILD-{n:02}": "enabled-native-build" for n in [2, 3, 4]},
            "AIQ-02": "enabled-native-messages",
            "AIQ-03": "enabled-typed-scoring",
            "AIQ-04": "enabled-typed-scoring",
            **{f"NOBS-{n:02}": "nebius-managed-observability" for n in [1, 2, 3]},
        }
    )
    if any(
        test.get("applies_to") != conditional.get(test["id"], "baseline") for test in acceptance
    ):
        errors.add("DELIVERY_APPLICABILITY")
    return sorted(errors)


def steering_errors(state):
    """Check declared reload/transition observations, not a running workflow."""
    errors = set()
    case = state["case"]
    steering = case["steering"]
    if state["admitted_command_id"] is not None and (
        steering is None or steering["command_id"] != state["admitted_command_id"]
    ):
        errors.add("STEERING_RELOAD")
    if steering is not None:
        applied = steering["state"] == "applied"
        expected_revision = steering["from_objective_revision"] + int(applied)
        if case["objective_revision"] != expected_revision or steering[
            "applied_objective_revision"
        ] != (expected_revision if applied else None):
            errors.add("STEERING_REVISION")
        if state["canceled_before_application"] and steering["state"] != "canceled":
            errors.add("STEERING_CANCELLATION")
    if state["transition_committed"] and not state["invalidation_committed"]:
        errors.add("STEERING_INVALIDATION")
    if (
        state["received_projection_version"] < state["displayed_projection_version"]
        and state["stale_response_applied"]
    ):
        errors.add("STALE_PROJECTION")
    return sorted(errors)


def reopen_errors(state):
    """Check synthetic admission observations, not authorization or runtime behavior."""
    errors = set()
    before, after = state["before"], state["after"]
    request, receipt = state["request"], state["receipt"]
    if state["actor_id"] not in state["permitted_actor_ids"]:
        errors.add("REOPEN_AUTHORITY")
    prior = state["prior_admission"]
    if prior is not None:
        if request != prior["request"]:
            errors.add("REOPEN_RETRY_CONFLICT")
        if receipt != prior["receipt"]:
            errors.add("REOPEN_RETRY_RECEIPT")
        if after != before or state["commit_records"] or state["new_successors"]:
            errors.add("REOPEN_RETRY_MUTATION")
        return sorted(errors)

    if not before["seal_id"] or before["phase"] not in {
        "resolved",
        "unresolved",
        "canceled",
        "blocked",
    }:
        errors.add("REOPEN_PREDECESSOR")
    if (
        request["generation"] != before["generation"]
        or request["expected_objective_revision"] != before["objective_revision"]
    ):
        errors.add("REOPEN_STALE")
    if (
        before["cleanup_pending"]
        or before["execution_health"] == "recovery_required"
        or before["unsettled_execution_ids"]
        or before["unresolved_effect_ids"]
    ):
        errors.add("REOPEN_UNSETTLED")
    expected_records = {
        "generation",
        "binding",
        "start_intent",
        "command",
        "receipt",
        "projection",
        "event",
        "outbox",
        "case_head",
    }
    records = state["commit_records"]
    if set(records) != expected_records or set(records.values()) != {state["transaction_id"]}:
        errors.add("REOPEN_ATOMICITY")
    successor = before["generation"] + 1
    if (
        after["generation"] != successor
        or len(state["new_successors"]) != 1
        or state["new_successors"] != [successor]
        or after["workflow_binding_id"] == before["workflow_binding_id"]
        or after["workflow_id"] == before["workflow_id"]
    ):
        errors.add("REOPEN_SUCCESSOR")
    if (
        receipt["case_id"] != before["case_id"]
        or receipt["generation"] != successor
        or receipt["sequence"] != 1
        or receipt["workflow_binding_id"] != after["workflow_binding_id"]
        or receipt["status"] != "received"
        or state["command_kind"] != "reopen"
        or state["command_payload"] != request
    ):
        errors.add("REOPEN_RECEIPT")
    if (
        state["start_identity"]["workflow_binding_id"] != after["workflow_binding_id"]
        or state["start_identity"]["workflow_id"] != after["workflow_id"]
        or set(state["start_attempt_ids"]) != {state["start_identity"]["id"]}
    ):
        errors.add("REOPEN_START")
    if (
        any(
            after[key] != before[key]
            for key in ("case_id", "jira_binding_id", "objective", "objective_revision")
        )
        or state["retained_predecessor"] != before
    ):
        errors.add("REOPEN_HISTORY")
    if (
        after["initiating_actor_id"] != state["actor_id"]
        or after["approval_ids"]
        or after["task_ids"]
        or after["task_grant_ids"]
        or after["context_refs"]
        or after["steering"] is not None
        or after["cancellation"] is not None
        or after["security_fence"] < before["security_fence"]
        or state["old_authority_uses"]
        or state["old_result_current_updates"]
    ):
        errors.add("REOPEN_AUTHORITY_TRANSFER")
    budget = before["budget"]
    if after["budget"] != budget:
        errors.add("REOPEN_BUDGET")
    if after["run_id"] is not None or receipt["run_id"] is not None:
        errors.add("REOPEN_EXECUTION")
    deadline = datetime.fromisoformat(after["deadline"])
    if not (
        datetime.fromisoformat(state["admitted_at"])
        < deadline
        <= min(
            datetime.fromisoformat(state["policy_deadline"]),
            datetime.fromisoformat(state["case_hard_deadline"]),
        )
    ):
        errors.add("REOPEN_DEADLINE")
    if (
        after["phase"] != "received"
        or after["projection_version"] != before["projection_version"] + 1
        or after["event_sequence"] != before["event_sequence"] + 1
        or after["conversation_sequence"] != before["conversation_sequence"]
        or state["event_type"] != "case_reopened"
    ):
        errors.add("REOPEN_PROJECTION")
    if (
        set(state["suppressed_jira_ids"]) != set(before["unsubmitted_jira_ids"])
        or state["old_jira_dispatch_ids"]
        or state["historical_current_projection_updates"]
    ):
        errors.add("REOPEN_DELIVERY_FENCE")
    return sorted(errors)
