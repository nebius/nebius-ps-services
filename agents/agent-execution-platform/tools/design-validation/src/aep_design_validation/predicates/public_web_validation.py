"""Read-only synthetic public-web contract checks; never an execution gateway."""

from copy import deepcopy
from datetime import datetime

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator
from .capability_validation import registry_errors

DIRECT = {"search", "extract", "map", "crawl"}


def shape_valid(domain, definition, value):
    """Resolve only the supplied local domain definitions."""
    return Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition},
        format_checker=FormatChecker(),
    ).is_valid(value)


def policy_errors(case, domain):
    """Compare synthetic reviewed bindings/quotes; do not verify their authority."""
    binding = case["integration"]
    policy = binding.get("public_web_policy")
    if policy is None:
        return ["PW_POLICY_REQUIRED"]
    values = [("IntegrationProfile", binding), ("ActionTemplate", case["action_template"])]
    values.extend(
        (definition, value)
        for family, definition in [
            ("mcp_servers", "MCPServerDefinition"),
            ("tools", "ToolDefinition"),
            ("tool_profiles", "ToolProfileDefinition"),
            ("skills", "SkillDefinition"),
        ]
        for value in case["registry"][family]
    )
    if not all(shape_valid(domain, definition, value) for definition, value in values):
        return ["PW_SHAPE"]

    errors = set(registry_errors(case))
    connection = case["connection"]
    if connection != {
        "endpoint": "https://mcp.tavily.com/mcp/",
        "credential_transport": "authorization_header",
        "credential_owner": "trusted_gateway",
        "human_attribution": False,
        "session_scope": "tenant_task",
    }:
        errors.add("PW_CONNECTION")
    allowed = set(policy["allowed_tools"])
    mapping = policy["tool_bindings"]
    tools = {tool["tool_id"]: tool for tool in case["registry"]["tools"]}
    profiles = {profile["profile_id"]: profile for profile in case["registry"]["tool_profiles"]}
    for profile_id, semantics in [("public-web", DIRECT), ("public-web-research", {"research"})]:
        permitted = {case["qualified_tool_bindings"][name] for name in semantics}
        if set(profiles.get(profile_id, {}).get("tool_ids", [])) - permitted:
            errors.add("PW_PROFILE_SCOPE")
    if (
        set(mapping) != allowed
        or len(set(mapping.values())) != len(mapping)
        or any(
            case["qualified_tool_bindings"].get(name) != tool_id
            for name, tool_id in mapping.items()
        )
        or set(mapping.values()) != set(binding["tool_definition_ids"])
    ):
        errors.add("PW_TOOL_BINDING")
    for name, tool_id in mapping.items():
        tool = tools.get(tool_id)
        if tool is None or tool["server_id"] != "tavily":
            errors.add("PW_TOOL_BINDING")
            continue
        expected = "active_read" if name == "research" else "passive_read"
        if tool["effect_class"] != expected:
            errors.add("PW_TOOL_CLASS")
        if (
            policy["max_output_bytes"] > tool["limits"]["max_output_bytes"]
            or policy["deadline_seconds"] > tool["limits"]["deadline_seconds"]
            or policy["max_concurrency"] > tool["limits"]["max_concurrency"]
        ):
            errors.add("PW_LIMIT_CLOSURE")
    if (
        policy["deadline_seconds"] > binding["deadline_seconds"]
        or policy["max_concurrency"] > binding["max_concurrency"]
    ):
        errors.add("PW_LIMIT_CLOSURE")
    if (
        policy["source_mode"] == "vendor_official" or policy["require_hard_domain_boundary"]
    ) and not policy["domain_allowlist"]:
        errors.add("PW_DOMAIN_SCOPE")
    if not set(policy["domain_allowlist"]) <= set(binding["source_allowlist"]):
        errors.add("PW_DOMAIN_SCOPE")
    for name in allowed & {"map", "crawl"}:
        if policy[name]["traversal_evidence_id"] not in case["qualified_traversal_ids"]:
            errors.add("PW_TRAVERSAL")

    def instant(value):
        # Preserve the documented Python 3.10 floor for RFC 3339 UTC values.
        return datetime.fromisoformat(value.upper().replace("Z", "+00:00"))

    pricing, quote = policy["pricing"], case["qualified_pricing"]
    now = instant(case["now"])
    if (
        any(pricing[key] != quote[key] for key in ["artifact_id", "artifact_digest"])
        or instant(pricing["valid_until"]) <= now
        or instant(pricing["valid_until"]) > instant(quote["valid_until"])
        or pricing["max_credit_price_microunits"] < quote["max_credit_price_microunits"]
    ):
        errors.add("PW_PRICING")
    for name in allowed & DIRECT:
        if pricing["direct_credit_ceilings"][name] < quote["direct_credit_ceilings"][name]:
            errors.add("PW_PRICING")
        if policy[name] != quote["argument_bounds"][name]:
            errors.add("PW_QUOTE_SCOPE")

    task = case["task"]
    selected = set(task["selected_tools"])
    role_tools = {
        tool_id
        for profile_id in case["role"]["tool_profiles"]
        for tool_id in profiles.get(profile_id, {}).get("tool_ids", [])
    }
    if not selected <= allowed or not {mapping.get(name) for name in selected} <= role_tools:
        errors.add("PW_TASK_SCOPE")
    if not set(task["required_tools"]) <= selected:
        errors.add("PW_REQUIRED_CAPABILITY")
    research = policy["research"]
    if ("research" in allowed) != (research is not None):
        errors.add("PW_RESEARCH_POLICY")
    if research is not None:
        if research["hard_internal_limits"] or policy["require_hard_domain_boundary"]:
            errors.add("PW_RESEARCH_LIMIT")
        for model in research["allowed_models"]:
            if (
                pricing["research_credit_ceilings"][model]
                < quote["research_credit_ceilings"][model]
            ):
                errors.add("PW_PRICING")
        template = case["action_template"]
        research_tool = tools.get(mapping.get("research"), {})
        if (
            template["effect_class"] != "active_read"
            or template["approval_requirement"] != "task_scope"
            or template["remote_idempotency"] != "reconcile_only"
            or template["compensation_template_id"] is not None
            or template["template_id"] != research_tool.get("action_template_id")
            or template["executor_id"] != research_tool.get("execution_route_id")
            or binding["writer_route_id"] != research_tool.get("execution_route_id")
            or template["max_duration_seconds"] > policy["deadline_seconds"]
        ):
            errors.add("PW_RESEARCH_TEMPLATE")
    verification = set(task["verification_tools"])
    admitted_verifiers = set(case["admitted_verification_tools"]) | (selected & {"extract"})
    if "research" in selected and (not verification or not verification <= admitted_verifiers):
        errors.add("PW_RESEARCH_VERIFICATION")
    return sorted(errors)


def receipt_errors(receipt):
    """Check declared accounting/authority transitions, not provider execution."""
    errors = set()
    ambiguous = (
        receipt["provider_outcome"] in {"unknown", "pending"}
        or receipt["billing_outcome"] == "unknown"
    )
    if receipt["submission_count"] > 1:
        errors.add("PW_DUPLICATE_SUBMISSION")
    if receipt["request_digest"] != receipt["authorized_digest"]:
        errors.add("PW_REQUEST_IDENTITY")
    if ambiguous and receipt["reservation_state"] != "held":
        errors.add("PW_UNKNOWN_SPEND")
    if ambiguous and receipt["cleanup_complete"]:
        errors.add("PW_UNKNOWN_CLEANUP")
    if receipt["cancelled"] and receipt["published_as_current"]:
        errors.add("PW_LATE_PUBLICATION")
    if receipt["claim_verified"] and not receipt["original_sources_verified"]:
        errors.add("PW_UNVERIFIED_CLAIM")
    if receipt["provider_cancel_claimed"] and not receipt["provider_cancel_evidence"]:
        errors.add("PW_UNPROVEN_CANCELLATION")
    if receipt["reserved_microunits"] < receipt["qualified_ceiling_microunits"]:
        errors.add("PW_RESERVATION")
    return sorted(errors)


def mutate(base, mutations):
    """Apply explicit fixture mutations to a disposable in-memory copy."""
    candidate = deepcopy(base)
    for mutation in mutations:
        cursor = candidate
        for part in mutation["path"][:-1]:
            cursor = cursor[part]
        if mutation.get("op") == "remove":
            del cursor[mutation["path"][-1]]
        else:
            cursor[mutation["path"][-1]] = mutation["value"]
    return candidate


def validate_public_web(load, check, domain):
    """Run the native static contract lane; all live qualification stays not-run."""
    fixtures = load("fixtures/public-web.json")
    for fixture in fixtures["cases"]:
        errors = policy_errors(mutate(fixtures["base"], fixture["mutations"]), domain)
        check(errors == fixture["expected_codes"], f"Public web policy {fixture['name']}: {errors}")
    for fixture in fixtures["receipts"]["cases"]:
        errors = receipt_errors(mutate(fixtures["receipts"]["base"], fixture["mutations"]))
        check(
            errors == fixture["expected_codes"], f"Public web receipt {fixture['name']}: {errors}"
        )
    catalog = load("capabilities.json")
    families = {row["server_id"]: row for row in catalog["server_families"]}
    check(
        families.get("tavily", {}).get("owner_component") == "mcp"
        and families.get("tavily", {}).get("deployment") == "hosted_http",
        "Tavily source owner and hosted deployment",
    )
    roles = load("support-agent-skills/catalog.json")["roles"]
    for role in roles:
        selected = set(role["tool_profiles"]) & {"public-web", "public-web-research"}
        check(
            selected
            == (
                {"public-web", "public-web-research"}
                if role["role_id"] == "knowledge-researcher"
                else set()
            ),
            f"Public web role ceiling {role['role_id']}",
        )
