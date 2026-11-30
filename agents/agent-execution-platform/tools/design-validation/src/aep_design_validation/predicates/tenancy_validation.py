"""Read-only contract checks over synthetic evidence; never runtime security proof."""

from copy import deepcopy
from ipaddress import ip_address
from urllib.parse import urlsplit

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def project_access_errors(state):
    """Compare scoped publications to independent authoritative ownership records."""
    errors = set()
    authority = state["authority"]
    if not authority["application_project_id"]:
        errors.add("PROJECT_REQUIRED")
    if state["project_status"] != "active" and state["published"]:
        errors.add("PROJECT_SUSPENDED")
    if state["observed_revisions"] != state["current_revisions"] and state["published"]:
        errors.add("PROJECT_STALE_AUTHORITY")
    for record in state["published"]:
        owner = state["stored_ownership"].get(record["id"])
        if owner is None or any(
            owner[key] != authority[key] for key in ("tenant_id", "application_project_id")
        ):
            errors.add("PROJECT_CROSS_SCOPE")
    if state["admin_only"] and state["published"]:
        errors.add("PROJECT_ADMIN_CONTENT")
    if state["task_resumed"] and not state["resume_command_authorized"]:
        errors.add("PROJECT_IMPLICIT_RESUME")
    return errors


def provisioning_errors(state):
    """Check ownership, activation CAS and once-only creation observations."""
    errors = set()
    if state["admitted_operation"] == "suspend" and (
        state["activated"] or not state["suspension_fence_committed"]
    ):
        errors.add("PROJECT_SUSPEND_FENCE")
    if state["activated"]:
        if (
            state["expected_revision"] != state["current_revision"]
            or state["expected_authorization_revision"] != state["current_authorization_revision"]
            or state["desired_status"] != "provisioning"
            or not state["initiator_authorized"]
            or state["admitted_operation"] == "create"
            and not state["creator_authorized"]
        ):
            errors.add("PROJECT_ACTIVATION_FENCE")
        if (
            state["namespace_binding"] != state["observed_binding"]
            or not state["policies_verified"]
            or not state["quota_verified"]
        ):
            errors.add("PROJECT_NAMESPACE_READINESS")
    if state["namespace_writers"] != ["project-lifecycle"]:
        errors.add("PROJECT_NAMESPACE_OWNER")
    if len(set(state["creation_transaction_ids"])) != 1:
        errors.add("PROJECT_BOOTSTRAP_ATOMICITY")
    if state["retry"] and (state["new_project_count"] or state["reseeded_assignment_count"]):
        errors.add("PROJECT_RETRY_MUTATION")
    if state["cloud_iam_created"] or state["caller_namespace_template"]:
        errors.add("PROJECT_AUTHORITY_EXPANSION")
    if state["tenant_reserved"] + state["new_reservation"] > state["tenant_limit"]:
        errors.add("PROJECT_AGGREGATE_QUOTA")
    if state["unknown_reservation_released"]:
        errors.add("PROJECT_UNKNOWN_CAPACITY")
    return errors


def budget_policy_errors(state, dimensions):
    """Validate finite signed-policy composition against observed global reservations."""
    errors = set()
    rows = state["policy"]["dimensions"]
    if len(rows) != len(dimensions) or {row["dimension"] for row in rows} != set(dimensions):
        errors.add("BUDGET_POLICY_DIMENSIONS")
    for row in rows:
        allocations = row["domain_allocations"]
        if sum(allocations.values()) > row["tenant_limit"]:
            errors.add("BUDGET_TENANT_ALLOCATION")
        if row["dimension"].startswith("execution_") and (
            allocations["knowledge_db"] or allocations["memory_db"]
        ):
            errors.add("BUDGET_NAMESPACE_OWNER")
    for dimension in dimensions:
        if sum(state["tenant_reservations"][dimension]) > state["global_limits"][dimension]:
            errors.add("BUDGET_GLOBAL_ALLOCATION")
    return errors


def budget_errors(state):
    """Check independent aggregate balances; concurrency still requires live trials."""
    errors = set()
    allocations = state["allocations"]
    if sum(allocations.values()) > state["tenant_limit"]:
        errors.add("BUDGET_TENANT_ALLOCATION")
    total = sum(p["settled"] + p["held"] for p in state["projects"].values())
    if total + state["proposed"] > allocations[state["domain"]]:
        errors.add("BUDGET_DOMAIN_EXHAUSTED")
    project = state["projects"][state["selected_project"]]
    if project["settled"] + project["held"] + state["proposed"] > state["project_limit"]:
        errors.add("BUDGET_PROJECT_EXHAUSTED")
    if (
        state["allocation_revision"] != state["current_revision"]
        or not state["restore_tail_replayed"]
    ):
        errors.add("BUDGET_REVISION")
    if state["unknown_released"]:
        errors.add("BUDGET_UNKNOWN_RELEASE")
    if state["namespace_total"] + state["namespace_proposed"] > state["namespace_limit"]:
        errors.add("BUDGET_NAMESPACE_EXHAUSTED")
    if len(state["project_states"]) + state["new_projects"] > state["max_projects"]:
        errors.add("BUDGET_PROJECT_COUNT")
    if state["lifecycle_allowance_before"] != state["lifecycle_allowance_after"]:
        errors.add("BUDGET_LIFECYCLE_RESET")
    if state["recipient_increase"] and not state["donor_reduction_acknowledged"]:
        errors.add("BUDGET_TRANSFER")
    return errors


def group_scope_errors(state):
    """Group ownership, role scope and assignment scope are independent inputs."""
    errors = set()
    if state["actor_scope"] == "project":
        if state["group_owner_project"] != state["actor_project"]:
            errors.add("PROJECT_GROUP_OWNER")
        if (
            state["assignment_project"] != state["actor_project"]
            or state["role_scope"] != "project"
            or state["role_definition_edited"]
        ):
            errors.add("PROJECT_ROLE_ESCALATION")
    if state["group_tenant"] != state["member_tenant"]:
        errors.add("PROJECT_MEMBER_TENANT")
    if state["remaining_usable_admins"] == 0 and not state["qualified_recovery"]:
        errors.add("PROJECT_LAST_ADMIN")
    return errors


def oidc_errors(state, limits):
    """Check declared protocol evidence, not JWT signatures, DNS or a live IdP."""
    errors = set()
    transaction = state["transaction"]
    for key in (
        "tenant",
        "connection",
        "revision",
        "issuer",
        "client",
        "callback",
        "purpose",
        "browser",
        "state",
        "nonce",
        "token_endpoint",
    ):
        if transaction[key] != state["observed"][key]:
            errors.add("OIDC_TRANSACTION_BINDING")
    if not state["single_use"] or not state["pkce_s256_verified"]:
        errors.add("OIDC_REPLAY_OR_PKCE")
    if not state["transaction_started_at"] <= state["now"] < state["transaction_expires_at"]:
        errors.add("OIDC_TRANSACTION_EXPIRED")
    if (
        state["response_iss_supported"]
        and state["response_iss"] != transaction["issuer"]
        or state["response_iss"] is not None
        and state["response_iss"] != transaction["issuer"]
    ):
        errors.add("OIDC_RESPONSE_ISSUER")
    if not state["response_iss_supported"] and not state["distinct_callback_qualified"]:
        errors.add("OIDC_MIXUP_DEFENSE")
    required_checks = {
        "signature",
        "issuer",
        "audience",
        "azp",
        "nonce",
        "expiry",
        "iat",
        "nbf",
        "subject",
    }
    if state["provider_kind"] == "entra":
        required_checks |= {"directory", "object"}
    checks = state["verified_token_checks"]
    if set(checks) != required_checks or any(value is not True for value in checks.values()):
        errors.add("OIDC_TOKEN_VALIDATION")
    if state["algorithm"] not in state["approved_algorithms"]:
        errors.add("OIDC_ALGORITHM")
    for endpoint in state["fetched_endpoints"]:
        parsed = urlsplit(endpoint["url"])
        if endpoint["url"] != state["approved_endpoints"].get(endpoint["purpose"]):
            errors.add("OIDC_FETCH_ENDPOINT")
        if (
            parsed.scheme != "https"
            or parsed.hostname not in state["approved_hosts"]
            or parsed.username is not None
            or parsed.password is not None
            or not endpoint["resolved_addresses"]
        ):
            errors.add("OIDC_FETCH_DESTINATION")
        for address in endpoint["resolved_addresses"]:
            try:
                allowed = ip_address(address).is_global
            except ValueError:
                allowed = False
            if not allowed:
                errors.add("OIDC_FETCH_DESTINATION")
    if (
        state["redirect_count"] > limits["max_redirects"]
        or state["response_bytes"] > limits["max_response_bytes"]
        or state["elapsed_ms"] > limits["timeout_ms"]
        or state["jwks_key_count"] > limits["max_jwks_keys"]
    ):
        errors.add("OIDC_FETCH_LIMIT")
    if state["metadata_digest"] != state["tested_metadata_digest"]:
        errors.add("OIDC_METADATA_DRIFT")
    if state["email_linked"] or state["provider_claim_granted_role"]:
        errors.add("OIDC_IDENTITY_ESCALATION")
    if state["session_issued"] and (
        errors or state["exchange_ambiguous"] or transaction["purpose"] != "login"
    ):
        errors.add("OIDC_INVALID_SESSION")
    return errors


def observation_errors(state, limits):
    """Derive eligible history from independently supplied committed source rows."""
    errors = set()
    if (
        state["cursor_scope"] != state["current_scope"]
        or state["now"] >= state["cursor_expires_at"]
    ):
        errors.add("OBSERVATION_CURSOR")
    rows = sorted(state["source_rows"], key=lambda row: row["sequence"])
    eligible = [
        row["id"]
        for row in rows
        if state["after_sequence"] < row["sequence"] <= state["snapshot_high_water"]
        and row["scope"] == state["current_scope"]["data_scope"]
        and row["published"]
        and row["lineage_authorized"]
        and row["exposable"]
        and row["producer_class"] == "investigative_tool"
    ]
    returned = state["returned_ids"]
    if (
        returned != eligible[: len(returned)]
        or len(returned) > state["limit"]
        or len(returned) < min(len(eligible), state["limit"])
        and not state["scan_truncated"]
    ):
        errors.add("OBSERVATION_ELIGIBILITY")
    if not 1 <= state["limit"] <= limits["max_page_size"]:
        errors.add("OBSERVATION_PAGE_LIMIT")
    if (
        state["output_bytes"] > limits["max_output_bytes"]
        or sum(state["token_parts"]) > limits["max_output_tokens"]
        or state["scanned_bytes"] > limits["max_scan_bytes"]
        or state["elapsed_ms"] > limits["max_scan_ms"]
    ):
        errors.add("OBSERVATION_BOUNDS")
    if (state["scan_truncated"] or len(eligible) > state["limit"]) and state[
        "coverage"
    ] != "partial":
        errors.add("OBSERVATION_COVERAGE")
    if state["raw_continuation_exposed"] or state["hidden_count_exposed"]:
        errors.add("OBSERVATION_CONFIDENTIALITY")
    if {r["id"] for r in rows} - set(state["persisted_receipts"]):
        errors.add("OBSERVATION_OUTCOME_DURABILITY")
    if state["unready_artifact_published"] or not state["receipt_disposition_atomic"]:
        errors.add("OBSERVATION_PUBLICATION")
    return errors


def integration_errors(state):
    """Cross-check project pipeline ownership against independently supplied records."""
    errors = set()
    scope = state["authenticated_scope"]
    if not state["project_admin_grant"]:
        errors.add("PROJECT_CONFIG_GRANT")
    if any(owner != scope for owner in state["configuration_owners"]):
        errors.add("PROJECT_CONFIG_SCOPE")
    if any(owner != scope for owner in state["source_owners"]):
        errors.add("PROJECT_SOURCE_SCOPE")
    if any(owner != scope for owner in state["graph_owners"]):
        errors.add("PROJECT_GRAPH_SCOPE")
    expected_keys = [
        [row[k] for k in ("tenant", "project", "connection", "provider_object")]
        for row in state["source_records"]
    ]
    if state["stored_source_keys"] != expected_keys:
        errors.add("PROJECT_SOURCE_IDENTITY")
    if state["deleted_projects"] != [state["deletion_project"]]:
        errors.add("PROJECT_SOURCE_DELETION")
    if any(
        row["tenant"] != scope[0] or set(row) != {"tenant", "user_id", "display_name"}
        for row in state["member_candidates"]
    ):
        errors.add("PROJECT_MEMBER_DISCLOSURE")
    return errors


def slack_selection_errors(state):
    """Verify supplied selection/commit observations, not a live Slack event exchange."""
    errors = set()
    transaction = state["transaction"]
    if any(transaction[key] != state["request"][key] for key in transaction):
        errors.add("SLACK_SELECTION_BINDING")
    if state["now"] >= state["expires_at"] or not state["identity_current"]:
        errors.add("SLACK_SELECTION_EXPIRED")
    if (
        state["selected_project"] not in state["authorized_projects"]
        or state["project_status"] != "active"
    ):
        errors.add("SLACK_SELECTION_AUTHORITY")
    if state["admitted_project"] != state["selected_project"]:
        errors.add("SLACK_SELECTION_PROJECT")
    if not state["committed_before_ack"] or len(set(state["commit_ids"])) != 1:
        errors.add("SLACK_SELECTION_ATOMICITY")
    if state["prior_case_id"] is not None and (
        state["case_id"] != state["prior_case_id"] or not state["same_intent"]
    ):
        errors.add("SLACK_SELECTION_REPLAY")
    return errors


def validate_tenancy(load, domain, check):
    """Wire project, OIDC and history contracts to scoped synthetic regressions."""
    catalog = load("tenancy.json")
    definitions = domain["$defs"]
    for name in catalog["project_scoped_definitions"]:
        check(
            "application_project_id" in definitions[name]["required"],
            f"Project scope required: {name}",
        )
    for name in catalog["tenant_only_definitions"]:
        check(
            "application_project_id" not in definitions[name].get("required", []),
            f"Tenant governance/publication clock remains distinct: {name}",
        )
    check("role_ids" not in definitions["AccessGroup"]["properties"], "No embedded group-role path")
    check(
        definitions["CacheEnvelope"]["properties"]["schema_version"] == {"const": 4},
        "Project-qualified cache envelope version",
    )
    api = load("openapi.json")["paths"]
    check(
        "/auth/callback" not in api and "/auth/callback/{connection_id}" in api,
        "Connection-specific callback has no legacy alias",
    )
    login = api["/auth/login"]["get"]
    check(
        any(p["name"] == "connection_id" and p["required"] for p in login["parameters"]),
        "Login requires explicit connection",
    )
    operations = {op["operationId"]: op for methods in api.values() for op in methods.values()}
    for operation_id in catalog["project_administration_operation_ids"]:
        operation = operations[operation_id]
        check(
            operation["x-access-scope"] == "project"
            and operation.get("x-authorization-protocol") == "IAM-ADMINISTRATION",
            "Project administration cannot use tenant-only authority: " + operation_id,
        )
    for name in [
        "GraphQuery",
        "SourceProfile",
        "ConfigurationChangeCreate",
        "CapabilityProbeEvidence",
        "ConfigurationPublicationReceipt",
    ]:
        check(
            "application_project_id" in definitions[name]["required"],
            "Project integration binding: " + name,
        )
    check(
        "suspend" in definitions["ProjectProvisioningReceipt"]["properties"]["operation"]["enum"],
        "Every lifecycle operation can return a truthful receipt",
    )
    execution = definitions["DeploymentProfile"]["properties"]["spec"]["properties"]
    check(
        "agents" not in execution["namespace_bindings"]["properties"]
        and "project_execution" in execution,
        "Dynamic project namespace configuration",
    )
    packaging = load("packaging.json")
    owners = [
        r for r in packaging["resource_ownership"] if r["lifecycle_owner"] == "project-lifecycle"
    ]
    check(len(owners) == 1 and owners[0]["chart_id"] is None, "Single dynamic namespace owner")
    fixtures = load("fixtures/tenancy.json")
    for fixture in fixtures["schema_fixtures"]:
        schema = {"$defs": definitions, "$ref": "#/$defs/" + fixture["definition"]}
        valid = Draft202012Validator(schema, format_checker=FormatChecker()).is_valid(
            fixture["value"]
        )
        check(valid == fixture["expected_valid"], "Tenancy schema: " + fixture["name"])
    evaluators = {
        "access": project_access_errors,
        "provisioning": provisioning_errors,
        "groups": group_scope_errors,
        "oidc": lambda state: oidc_errors(state, catalog["federation_fetch_limits"]),
        "observations": lambda state: observation_errors(state, catalog["observation_limits"]),
        "integration": integration_errors,
        "slack_selection": slack_selection_errors,
        "budgets": budget_errors,
        "budget_policy": lambda state: budget_policy_errors(
            state, catalog["budget_policy"]["dimensions"]
        ),
    }
    for name, family in fixtures["families"].items():
        for fixture in family["cases"]:
            state = deepcopy(family["base"])
            for patch in fixture["patches"]:
                target = state
                for key in patch["path"][:-1]:
                    target = target[key]
                target[patch["path"][-1]] = patch["value"]
            actual = sorted(evaluators[name](state))
            check(
                actual == fixture["expected_errors"], f"Tenancy {name}/{fixture['name']}: {actual}"
            )
