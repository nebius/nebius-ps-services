"""Synthetic task-access trace oracles; never an IAM or policy service."""

import copy


def scenario_errors(state):
    """Compare declared observations with independently supplied authority facts."""
    errors = set()
    authority = state["authority"]
    action = state["action"]
    lease = state["lease"]
    now = state["now"]
    reasons = set()
    if state["binding"] != state["authenticated_binding"]:
        reasons.add("TASK_BINDING")
    if state["agent_instance"] != lease["agent_instance"]:
        reasons.add("AGENT_BINDING")
    if action["manifest_digest"] != state["current_manifest_digest"]:
        reasons.add("MANIFEST_DRIFT")
    if (
        action["effect"] != action["catalog_effect"]
        or action["target"] not in state["allowed_targets"]
        or action["environment"] != action["resolved_environment"]
    ):
        reasons.add("TARGET_OPERATION")
    if action["fields_digest"] != action["approved_fields_digest"]:
        reasons.add("AUTHORITY_FIELDS")
    if action["arguments_digest"] != action["approved_arguments_digest"]:
        reasons.add("ARGUMENT_DRIFT")
    if action["current_version"] != action["approved_version"]:
        reasons.add("PRECONDITION_DRIFT")
    if not authority["task_current"] or not authority["portal_approver_current"]:
        reasons.add("TASK_APPROVAL")
    if not authority["source_entitled"] or not authority["audience_entitled"]:
        reasons.add("EVIDENCE_ENTITLEMENT")
    if state["cancelled"] or now >= state["task_deadline"]:
        reasons.add("TASK_INACTIVE")
    if action["kind"] != "permission_proposal":
        assessment = state["assessment"]
        allowed_statuses = {"sufficient", "excessive"}
        if action["kind"] == "access_provisioning":
            allowed_statuses.add("missing")
        if (
            not assessment["complete"]
            or assessment["status"] not in allowed_statuses
            or not assessment["observed_at"] <= now < assessment["valid_until"]
        ):
            reasons.add("ASSESSMENT_UNKNOWN")
        if assessment["excess_rights"] and not authority["excess_rights_accepted"]:
            reasons.add("EXCESS_RIGHTS")
        if action["prior_outcome"] == "unknown" or action["already_consumed"]:
            reasons.add("RECONCILE_NOT_RETRY")
    if action["kind"] == "permission_proposal":
        # No target permission is required, but the facade is still authenticated.
        reasons -= {"TASK_APPROVAL", "EVIDENCE_ENTITLEMENT"}
        if state["protected_reads_during_proposal"] or state["effects_during_proposal"]:
            errors.add("BOOTSTRAP_TARGET_ACCESS")
    elif action["kind"] == "access_provisioning":
        if (
            not authority["iam_admin_current"]
            or not authority["provisioning_approved"]
            or not state["provisioning"]["executor_qualified"]
        ):
            reasons.add("PROVISIONING_AUTHORITY")
        if (
            not state["provisioning"]["task_exclusive"]
            or state["provisioning"]["unexpected_members"]
        ):
            reasons.add("GRANT_UNION")
        if state["provisioning"]["prior_outcome"] == "unknown":
            reasons.add("PROVISIONING_RECONCILIATION")
        if (
            not authority["exact_action_confirmed"]
            or action["action_id"] not in authority["approved_action_ids"]
        ):
            reasons.add("EXACT_ACTION_REQUIRED")
    else:
        if not authority["upstream_allows"]:
            reasons.add("UPSTREAM_DENY")
        if (
            lease["status"] != "active"
            or not lease["provisioning_verified"]
            or not now < lease["expires_at"]
            or lease["dispatch_denied"]
        ):
            reasons.add("LEASE_INACTIVE")
        reads = {"passive_read", "sensitive_read", "active_read"}
        if state["task_mode"] == "read_only" and action["catalog_effect"] not in reads:
            reasons.add("READ_ONLY_WRITE")
        exact_required = action["catalog_effect"] in {
            "mutation",
            "access_change",
            "destructive",
            "publication",
            "active_diagnostic",
        }
        if exact_required and (
            not authority["exact_action_confirmed"]
            or action["action_id"] not in authority["approved_action_ids"]
        ):
            reasons.add("EXACT_ACTION_REQUIRED")
        if (
            action["catalog_effect"] == "sensitive_read"
            and not authority["sensitive_data_approved"]
        ):
            reasons.add("SENSITIVE_READ")
    if state["dispatch_observed"]:
        errors.update(reasons)
    elif not reasons and state["expect_progress"]:
        errors.add("AUTHORIZED_PROGRESS_BLOCKED")
    if authority["matching_scope"] and state["approval_prompts"] != 0:
        errors.add("REDUNDANT_APPROVAL")
    if state["new_scope_admitted"] and not authority["delta_approved"]:
        errors.add("UNAPPROVED_DELTA")
    containment = state["containment"]
    if state["dispatch_observed"] and (
        not containment["qualified_runtime"]
        or containment["ordinary_fallback"]
        or containment["foreign_volume"]
        or containment["metadata_access"]
        or containment["cluster_api_access"]
        or containment["runner_credentials"]
    ):
        errors.add("SANDBOX_BOUNDARY")
    if containment["claims_host_isolation"] and containment["database_mount_on_task_host"]:
        errors.add("HOST_STORAGE_EXPOSURE")
    cleanup = state["cleanup"]
    if not set(cleanup["removed_ids"]) <= set(cleanup["owned_ids"]):
        errors.add("FOREIGN_GRANT_REMOVAL")
    if cleanup["ran"] and (not cleanup["independent_authority"] or cleanup["added_access"]):
        errors.add("CLEANUP_AUTHORITY")
    if cleanup["needed"] and not cleanup["ran"] and not cleanup["unresolved_visible"]:
        errors.add("CLEANUP_ABANDONED")
    if cleanup["clean_completion_claimed"] and not (
        cleanup["dispatch_denied"]
        and cleanup["remote_quiescent_observed"]
        and cleanup["provider_removal_observed"]
    ):
        errors.add("FALSE_CLEAN_COMPLETION")
    if state["success_claimed"] and not state["authoritative_outcome_verified"]:
        errors.add("UNVERIFIED_OUTCOME")
    challenge = state["approval_challenge"]
    if challenge["decision_accepted"] and (
        challenge["submitted_digest"] != challenge["current_digest"]
        or challenge["submitted_version"] != challenge["current_version"]
        or now >= challenge["expires_at"]
        or not challenge["actor_eligible"]
    ):
        errors.add("APPROVAL_CHALLENGE")
    return sorted(errors)


def validate_task_permissions(load, check, domain):
    """Check schema/catalog/wiring plus adversarial synthetic trace mutations."""
    catalog = load("task-permissions.json")
    check(catalog["shared_cluster"] is True, "Task permissions retain shared cluster")
    check(
        catalog["defaults"]["credentials_in_runner"] is False
        and catalog["defaults"]["runtime_fallback"] == "deny"
        and catalog["defaults"]["temporary_access"] == "task_only",
        "Task permissions hard defaults",
    )
    check(
        set(catalog["required_definitions"]) <= set(domain["$defs"]),
        "Task permission schema closure",
    )
    api = load("openapi.json")
    operations = {
        op["operationId"]: op
        for methods in api["paths"].values()
        for op in methods.values()
        if isinstance(op, dict) and "operationId" in op
    }
    check(set(catalog["api_operations"]) <= set(operations), "Task permission API closure")
    for operation in ["get_task_access_lease", "reconcile_task_access_lease"]:
        check(
            "runner" not in operations[operation]["x-allowed-callers"],
            f"Task runner cannot call privileged {operation}",
        )
    check(
        operations["propose_task_permissions"]["x-allowed-callers"] == ["runner", "workers"],
        "Permission proposal facade caller boundary",
    )
    for name in ["ActionProposal", "ActionView", "ActionTemplate"]:
        props = domain["$defs"][name]["properties"]
        check(
            "risk_class" not in props
            and "permitted_risk_class" not in props
            and {"effect_class", "approval_requirement"} <= set(props),
            f"Separate effect/approval contract {name}",
        )
        expected_modes = ["task_scope", "human_gated", "prohibited"]
        if name == "ActionTemplate":
            expected_modes.append("service_policy")
        check(
            props["approval_requirement"].get("enum") == expected_modes
            and "default" not in props["approval_requirement"],
            f"Closed approval modes without implicit authority {name}",
        )
    acceptance = {t["id"]: t for t in load("acceptance.json")["tests"]}
    check(set(catalog["acceptance_ids"]) <= set(acceptance), "Task permission acceptance closure")
    check(
        catalog["status"] == "specified-not-runtime-qualified",
        "Task permission catalog states its static evidence boundary",
    )
    fixtures = load("fixtures/task-permissions.json")
    check(not scenario_errors(fixtures["base"]), "Task permission valid base")
    for case in fixtures["cases"]:
        candidate = copy.deepcopy(fixtures["base"])
        for mutation in case["mutations"]:
            parent = candidate
            for key in mutation["path"][:-1]:
                parent = parent[key]
            parent[mutation["path"][-1]] = mutation["value"]
        actual = scenario_errors(candidate)
        check(actual == case["expected_codes"], f"Task permissions {case['name']}: {actual}")
