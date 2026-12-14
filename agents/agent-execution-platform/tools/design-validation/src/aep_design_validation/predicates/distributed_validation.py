"""Static contract checks; supplied snapshots are not runtime qualification evidence."""

import copy

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def deployment_policy_errors(policy, ceilings):
    """Require explicit finite limits no higher than the release ceilings."""
    errors = set()
    for key, ceiling in ceilings.items():
        if type(policy.get(key)) is not int or not 0 < policy[key] <= ceiling:
            errors.add("GRAPH_POLICY_LIMIT")
    if not (
        0
        < policy["max_pending_runs_per_project"]
        <= policy["max_pending_runs_per_tenant"]
        <= policy["max_pending_runs_global"]
    ):
        errors.add("GRAPH_QUEUE_ORDER")
    return sorted(errors)


def snapshot_errors(snapshot):
    """Evaluate explicit authority and conservation predicates on a synthetic snapshot."""
    errors = set()
    groups = snapshot["groups"]
    repositories = snapshot["repository_selection_ids"]
    if len(repositories) != len(set(repositories)):
        errors.add("DUPLICATE_REPOSITORY")
    if any(
        snapshot["result_" + field] != snapshot["current_" + field]
        for field in ("checkout", "attempt", "recovery")
    ):
        errors.add("CHECKOUT_FENCE")
    if snapshot["result_manifest"] != snapshot["current_manifest"]:
        errors.add("MANIFEST_FENCE")
    if snapshot["repository_mode"] == "inspect" and snapshot["repository_changed"]:
        errors.add("REPOSITORY_MODE")
    if (
        snapshot["expected_base"] != snapshot["observed_base"]
        or not snapshot["repository_source_authorized"]
    ):
        errors.add("REPOSITORY_SOURCE")
    if any(len(group["tasks"]) > 100 for group in groups):
        errors.add("GROUP_LIMIT")
    tasks = [task for group in groups for task in group["tasks"]]
    if len(tasks) != len(set(tasks)):
        errors.add("DUPLICATE_TASK")
    if sum(group["reservation"] for group in groups) > snapshot["parent_remaining"]:
        errors.add("BUDGET_OVERALLOCATION")
    if snapshot["result_epoch"] != snapshot["current_epoch"]:
        errors.add("STALE_OWNER")
    if snapshot["result_run"] != snapshot["current_run"]:
        errors.add("RUN_BOUNDARY")
    if snapshot["result_assignment"] != snapshot["current_assignment"]:
        errors.add("ASSIGNMENT_FENCE")
    if snapshot["promote"] and (
        not snapshot["writer_quiescent"]
        or not snapshot["combined_validation"]
        or snapshot["expected_head"] != snapshot["current_head"]
    ):
        errors.add("INTEGRATION_FENCE")
    if snapshot["cleanup_unknown"] and snapshot["reservation_released"]:
        errors.add("UNCERTAIN_CAPACITY")
    if snapshot["artifact_project"] != snapshot["task_project"]:
        errors.add("PROJECT_BOUNDARY")
    if snapshot["artifact_tenant"] != snapshot["task_tenant"]:
        errors.add("TENANT_BOUNDARY")
    if snapshot["activate"] and (
        not snapshot["installer_authorized"]
        or snapshot["tested_digest"] != snapshot["candidate_digest"]
        or snapshot["tested_policy"] != snapshot["current_policy"]
    ):
        errors.add("ACTIVATION_FENCE")
    if not set(snapshot["mandatory_components"]) <= set(snapshot["effective_components"]):
        errors.add("MANDATORY_COMPONENT")
    elif [
        component
        for component in snapshot["effective_components"]
        if component in snapshot["mandatory_components"]
    ] != snapshot["mandatory_components"]:
        errors.add("MANDATORY_ORDER")
    if len(snapshot["effective_components"]) != len(set(snapshot["effective_components"])):
        errors.add("IDENTITY_COLLISION")
    if snapshot["dispatch"] and (
        snapshot["revoked"]
        or not snapshot["core_authorized_after_hooks"]
        or snapshot["required_hook_failed"]
        or snapshot["session_bundle"] != snapshot["current_bundle"]
    ):
        errors.add("DISPATCH_FENCE")
    return sorted(errors)


def validate_distributed_contracts(load, check):
    """Verify schema examples, scoped wiring and independent negative predicates."""
    domain = load("schemas/domain.schema.json")
    fixtures = load("fixtures/distributed.json")
    for fixture in fixtures["schemas"]:
        schema = {"$defs": domain["$defs"], "$ref": "#/$defs/" + fixture["definition"]}
        issues = list(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(
                fixture["value"]
            )
        )
        check(
            (not issues) == fixture["valid"],
            f"Distributed schema {fixture['name']}: {[issue.message for issue in issues]}",
        )
    for fixture in fixtures["snapshots"]:
        snapshot = copy.deepcopy(fixtures["base_snapshot"])
        snapshot.update(fixture["changes"])
        check(
            snapshot_errors(snapshot) == fixture["errors"],
            f"Distributed predicates {fixture['name']}",
        )
    execution = load("distributed-execution.json")
    extensions = load("extensions.json")
    limits = execution["graph_limits"]
    for key, ceiling in limits.items():
        check(
            domain["$defs"]["DistributedExecutionPolicy"]["properties"][key]["maximum"] == ceiling,
            "Graph schema and release ceiling " + key,
        )
    for case in fixtures["deployment_policy_cases"]:
        policy = dict(fixtures["deployment_policy"], **case["changes"])
        issues = deployment_policy_errors(policy, limits)
        check(issues == case["errors"], f"Distributed policy {case['name']}: {issues}")
    for fixture in load("fixtures/domain.json")["fixtures"]:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            issues = deployment_policy_errors(
                fixture["value"]["spec"]["distributed_execution"], limits
            )
            check(not issues, f"Deployment graph policy {fixture['name']}: {issues}")

    dimensions = {
        "tasks": "max_tasks_per_run",
        "groups": "max_groups_per_run",
        "edges": "max_dependency_edges_per_run",
        "depth": "max_dependency_depth",
        "revisions": "max_graph_revisions_per_run",
        "pending_runs": "max_pending_runs_per_project",
    }
    check(
        all(type(limits.get(key)) is int and limits[key] > 0 for key in dimensions.values()),
        "Finite distributed graph limits",
    )
    for case in fixtures["graph_cases"]:
        errors = (
            ["GRAPH_BOUND"]
            if any(case["counts"][key] > limits[value] for key, value in dimensions.items())
            else []
        )
        check(errors == case["expected_codes"], f"Graph bounds {case['name']}")

    check(
        execution["max_tasks_per_group"] == 100
        and execution["qualification_target_active_agents"] == 10000,
        "Distributed qualification target and bounded group policy",
    )
    check(
        extensions["effective_order"] == ["platform", "tenant_mandatory", "project"]
        and not extensions["human_install_approval_required"]
        and not extensions["git_review_required"],
        "Hosted self-service inheritance",
    )
    check(
        set(extensions["installation_states"])
        == set(domain["$defs"]["ExtensionInstallation"]["properties"]["state"]["enum"]),
        "Extension state parity",
    )
    check(extensions["mcp_revision"] == "2026-07-28", "Exact hosted MCP protocol")
    access = load("human-access.json")
    roles = {row["role_id"]: set(row["permissions"]) for row in access["builtin_roles"]}
    check(
        "tenant.tools.manage" in roles["tenant-administrator"]
        and not roles["tenant-administrator"] & {"case.read", "project.runs.read"},
        "Foundation governance does not grant project content",
    )
    check(
        {"project.tools.install", "project.tools.manage"} <= roles["project-administrator"],
        "Project administrator owns scoped extension lifecycle",
    )
    operations = {
        operation["operationId"]: operation
        for path in load("openapi.json")["paths"].values()
        for method, operation in path.items()
        if method in {"get", "post", "put", "patch", "delete"}
    }
    for scope in ["project", "tenant"]:
        for verb in [
            "install",
            "upgrade",
            "validate",
            "test",
            "activate",
            "disable",
            "remove",
            "revoke",
            "rollback",
            "get",
        ]:
            check(f"{verb}_{scope}_extension" in operations, "Hosted lifecycle route closure")
    for verb in [
        "create_project_run",
        "get_project_run",
        "list_run_task_groups",
        "list_run_group_tasks",
        "steer_project_run",
        "cancel_project_run",
    ]:
        check(verb in operations, "Distributed Run route closure")
