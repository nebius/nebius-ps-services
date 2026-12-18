"""Pure public-web eligibility over caller-authenticated current observations.

The caller owns authentication, freshness and atomicity of ``current`` and
``qualification``. Comparing these projections neither qualifies a provider nor
issues a grant, reserves money, executes tools or persists a scope allowance.
Only packaged schemas are read. Inputs are unchanged on admission and denial.
"""

from __future__ import annotations

import hashlib
from typing import Any

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain_budgets.inputs import validated as validate_budget_request
from ai_support.wire_time import instant_key

_REGISTRY = ContractRegistry()
_DIRECT = frozenset({"search", "extract", "map", "crawl"})
_TOOLS = _DIRECT | {"research"}
_PROFILES = frozenset({"public-web", "public-web-research"})
_CURRENT_FIELDS = {
    "authorized",
    "integration_available",
    "allowed_tools",
    "available_tool_ids",
    "revoked_tool_ids",
    "revoked_profile_ids",
    "policy_sha256",
}
_QUALIFICATION_FIELDS = {
    "tool_bindings",
    "pricing",
    "traversal_evidence_ids",
    "action_template",
    "admitted_verification_tools",
}
_PRICE_FIELDS = {
    "artifact_id",
    "artifact_digest",
    "valid_until",
    "max_credit_price_microunits",
    "direct_credit_ceilings",
    "research_credit_ceilings",
}


def _json(value):
    """Reject non-JSON types and numeric coercion before schema comparisons."""
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if depth > 32 or count > 100000:
            raise ValueError("Admission input exceeds structural limits")
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("JSON object keys must be strings")
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif (
            item is not None
            and type(item) is not str
            and type(item) is not bool
            and type(item) is not int
        ):
            raise ValueError("Admission requires exact JSON scalar types")
    canonical_json(value)


def _object(value, fields):
    if type(value) is not dict or value.keys() != fields:
        raise ValueError("Observation fields must be complete and exact")


def _strings(value, allowed=None):
    if type(value) is not list or any(
        type(item) is not str or not item or len(item) > 512 for item in value
    ):
        raise ValueError("An array of nonempty identifiers is required")
    result = set(value)
    if len(result) != len(value) or (allowed is not None and not result <= allowed):
        raise ValueError("Duplicate or unknown identifiers")
    return result


def _timestamp(value: object) -> tuple[int, str]:
    if type(value) is not str:
        raise ValueError("An explicit timestamp with offset is required")
    return instant_key(value)


def _catalog(rows, definition, identity):
    if type(rows) is not list:
        raise ValueError("A catalog must be an array")
    result = {}
    for row in rows:
        _REGISTRY.validate(definition, row)
        key = row[identity]
        if key in result:
            raise ValueError("Duplicate catalog identity")
        result[key] = row
    return result


def _qualification(value):
    _object(value, _QUALIFICATION_FIELDS)
    bindings = value["tool_bindings"]
    if type(bindings) is not dict or not bindings or not bindings.keys() <= _TOOLS:
        raise ValueError("Unknown qualified semantic tool")
    _strings(list(bindings.values()))
    _strings(value["traversal_evidence_ids"])
    _strings(value["admitted_verification_tools"])
    _object(value["pricing"], _PRICE_FIELDS | {"argument_bounds"})
    _object(value["pricing"]["argument_bounds"], _DIRECT)


def _bindings(policy, integration, tools, profiles, qualification):
    enabled = set(policy["allowed_tools"])
    bindings = policy["tool_bindings"]
    qualified = qualification["tool_bindings"]
    if (
        bindings.keys() != enabled
        or len(set(bindings.values())) != len(bindings)
        or any(qualified.get(name) != tool_id for name, tool_id in bindings.items())
        or set(integration["tool_definition_ids"]) != set(bindings.values())
    ):
        raise ValueError("Enabled tools must bind exact qualified identities")
    if not profiles.keys() <= _PROFILES:
        raise ValueError("Unknown public-web profile")
    for profile_id, profile in profiles.items():
        members = _strings(profile["tool_ids"])
        names = _DIRECT if profile_id == "public-web" else {"research"}
        permitted = {qualified[name] for name in names if name in qualified}
        if not members <= permitted or not members <= tools.keys():
            raise ValueError("Tool profile exceeds its semantic ceiling")
        expected_effect = "passive_read" if profile_id == "public-web" else "active_read"
        if any(tools[tool_id]["effect_class"] != expected_effect for tool_id in members):
            raise ValueError("Tool profile has an incompatible effect class")
    for name, tool_id in bindings.items():
        tool = tools.get(tool_id)
        profile_id = "public-web-research" if name == "research" else "public-web"
        if tool is None or tool_id not in profiles.get(profile_id, {}).get("tool_ids", []):
            raise ValueError("Enabled tool is absent from its declared profile")
        if (
            tool["kind"] != "mcp"
            or tool["server_id"] != integration["mcp_server_id"]
            or tool["effect_class"] != ("active_read" if name == "research" else "passive_read")
            or any(policy[field] > tool["limits"][field] for field in tool["limits"])
        ):
            raise ValueError("Tool binding or execution limits differ from policy")
    passive_names = {tools[bindings[name]]["name"] for name in enabled & _DIRECT}
    if _strings(integration["allowed_read_tools"]) != passive_names:
        raise ValueError("Passive allowlist must contain exactly the direct tool names")


def _pricing(policy, qualification, now):
    quote = qualification["pricing"]
    quoted_price = {field: quote[field] for field in _PRICE_FIELDS}
    # Reuse the normative typed owner for both the quote and its argument bounds.
    _REGISTRY.validate(
        "PublicWebPolicy", {**policy, **quote["argument_bounds"], "pricing": quoted_price}
    )
    price = policy["pricing"]
    if (
        any(price[field] != quote[field] for field in ("artifact_id", "artifact_digest"))
        or not now < _timestamp(price["valid_until"]) <= _timestamp(quote["valid_until"])
        or price["max_credit_price_microunits"] < quote["max_credit_price_microunits"]
    ):
        raise ValueError("Pricing identity, expiry or credit price is insufficient")
    for name in set(policy["allowed_tools"]) & _DIRECT:
        if (
            canonical_json(policy[name]) != canonical_json(quote["argument_bounds"][name])
            or price["direct_credit_ceilings"][name] < quote["direct_credit_ceilings"][name]
        ):
            raise ValueError("Direct limits require an exact sufficient pricing quote")
    if policy["research"] is not None and any(
        price["research_credit_ceilings"][model] < quote["research_credit_ceilings"][model]
        for model in policy["research"]["allowed_models"]
    ):
        raise ValueError("Research model quote is insufficient")


def _policy(integration, tools, profiles, qualification, now):
    _REGISTRY.validate("IntegrationProfile", integration)
    policy = integration.get("public_web_policy")
    _REGISTRY.validate("PublicWebPolicy", policy)
    if type(policy["version"]) is not int or policy["version"] != 1:
        raise ValueError("Unsupported public-web policy version")
    if (
        not set(policy["domain_allowlist"]) <= _strings(integration["source_allowlist"])
        or (policy["source_mode"] == "vendor_official" and not policy["domain_allowlist"])
        or any(
            policy[field] > integration[field] for field in ("deadline_seconds", "max_concurrency")
        )
    ):
        raise ValueError("Policy exceeds integration scope or limits")
    _bindings(policy, integration, tools, profiles, qualification)
    _pricing(policy, qualification, now)
    for name in {"map", "crawl"} & set(policy["allowed_tools"]):
        if (
            not policy["domain_allowlist"]
            or policy[name]["allow_external"] is not False
            or policy[name]["traversal_evidence_id"] not in qualification["traversal_evidence_ids"]
        ):
            raise ValueError("Discovery requires bounded qualified traversal")
    research = policy["research"]
    if ("research" in policy["allowed_tools"]) != (research is not None):
        raise ValueError("Research eligibility must agree with the enabled tools")
    if research is not None:
        if (
            type(research["max_jobs_per_scope"]) is not int
            or research["max_jobs_per_scope"] != 1
            or research["hard_internal_limits"]
            or policy["require_hard_domain_boundary"]
        ):
            raise ValueError("Research cannot satisfy the requested hard boundaries")
        template = qualification["action_template"]
        _REGISTRY.validate("ActionTemplate", template)
        tool = tools[policy["tool_bindings"]["research"]]
        if (
            template["effect_class"] != "active_read"
            or template["approval_requirement"] != "task_scope"
            or template["remote_idempotency"] != "reconcile_only"
            or template["compensation_template_id"] is not None
            or template["template_id"] != tool["action_template_id"]
            or template["executor_id"] != tool["execution_route_id"]
            or template["executor_id"] != integration["writer_route_id"]
            or template["max_duration_seconds"] > policy["deadline_seconds"]
        ):
            raise ValueError("Research requires the exact reviewed active-read template")
    elif qualification["action_template"] is not None:
        _REGISTRY.validate("ActionTemplate", qualification["action_template"])
    return policy


def _decision(selected, admitted, bindings, required):
    missing = selected - admitted
    if missing & required:
        raise ValueError("Required public-web capability is currently unavailable")
    return {
        "admitted_tools": sorted(admitted),
        "tool_bindings": {name: bindings[name] for name in sorted(admitted)},
        "passive_tool_ids": sorted(bindings[name] for name in admitted & _DIRECT),
        "active_tool_ids": [bindings["research"]] if "research" in admitted else [],
        "missing_coverage": sorted(missing),
        "qualified_for_runtime": False,
    }


def admit(
    *, role_id, role_profiles, task, integration, tools, tool_profiles, qualification, current, now
):
    """Return detached eligible bindings or raise ValueError on invalid admission.

    Task tool names are semantic names; current availability and revocations use
    exact tool IDs. A valid configuration may lose optional coverage under the
    current intersection. Malformed configuration never becomes missing coverage.
    """
    for value in (
        role_id,
        role_profiles,
        task,
        integration,
        tools,
        tool_profiles,
        qualification,
        current,
        now,
    ):
        _json(value)
    _strings([role_id])
    roles = _strings(role_profiles, _PROFILES)
    _object(task, {"selected_tools", "required_tools", "verification_tools"})
    selected = _strings(task["selected_tools"], _TOOLS)
    required = _strings(task["required_tools"], _TOOLS)
    verifiers = _strings(task["verification_tools"])
    if not required <= selected:
        raise ValueError("Required tools must be explicitly selected")
    if (roles or selected) and role_id != "knowledge-researcher":
        raise ValueError("Only knowledge-researcher may select public-web profiles")
    if (selected & _DIRECT and "public-web" not in roles) or (
        "research" in selected and "public-web-research" not in roles
    ):
        raise ValueError("Task exceeds the role profile ceiling")
    _object(current, _CURRENT_FIELDS)
    if current["authorized"] is not True or type(current["integration_available"]) is not bool:
        raise ValueError("Current authorization and exact availability evidence are required")
    allowed = _strings(current["allowed_tools"], _TOOLS)
    available = _strings(current["available_tool_ids"])
    revoked = _strings(current["revoked_tool_ids"])
    revoked_profiles = _strings(current["revoked_profile_ids"], _PROFILES)
    instant = _timestamp(now)
    catalog = _catalog(tools, "ToolDefinition", "tool_id")
    _strings([tool["name"] for tool in catalog.values()])
    profiles = _catalog(tool_profiles, "ToolProfileDefinition", "profile_id")
    if qualification is not None:
        _qualification(qualification)
    if integration is None:
        if current["policy_sha256"] is not None:
            raise ValueError("Absent integration cannot bind a current policy")
        return _decision(selected, set(), {}, required)
    if qualification is None:
        raise ValueError("Configured public web requires trusted qualification observations")
    policy = _policy(integration, catalog, profiles, qualification, instant)
    if current["policy_sha256"] != hashlib.sha256(canonical_json(policy)).hexdigest():
        raise ValueError("Current policy identity differs from the exact configured policy")
    if not selected <= set(policy["allowed_tools"]):
        raise ValueError("Task exceeds configured policy scope")
    bindings = policy["tool_bindings"]
    if "research" in selected:
        routes = set(qualification["admitted_verification_tools"])
        if "extract" in selected:
            routes.add("extract")
        if not verifiers or not verifiers <= routes:
            raise ValueError("Research requires an explicitly admitted source-verification route")
    admitted = {
        name
        for name in selected & allowed
        if current["integration_available"]
        and bindings[name] in available - revoked
        and ("public-web-research" if name == "research" else "public-web") not in revoked_profiles
    }
    if "research" in admitted and not any(
        (route == "extract" and route in admitted)
        or (route != "extract" and route in qualification["admitted_verification_tools"])
        for route in verifiers
    ):
        admitted.remove("research")
    return _decision(selected, admitted, bindings, required)


def _direct_policy(
    admission: dict[str, Any], tool: str, tool_id: str, policy_sha256: str
) -> dict[str, Any]:
    """Compare one passive binding against the full current intersection."""
    if (
        type(admission) is not dict
        or type(tool) is not str
        or tool not in _DIRECT
        or type(tool_id) is not str
        or type(policy_sha256) is not str
    ):
        raise ValueError("Invalid direct tool binding")
    decision = admit(**admission)
    if (
        decision["tool_bindings"].get(tool) != tool_id
        or admission["current"]["policy_sha256"] != policy_sha256
    ):
        raise ValueError("Direct tool binding is no longer current")
    return admission["integration"]["public_web_policy"]


def _priced_attempt(
    *,
    policy: dict[str, Any],
    now: str,
    reservation: dict[str, Any],
    credits: int,
    duration: int,
    task_calls: int,
    tenant_in_flight: int,
    provider_in_flight: int,
) -> dict[str, Any]:
    """Apply the common web tool limits before handing off to the budget owner."""
    if (
        type(reservation) is not dict
        or "amounts" in reservation
        or type(task_calls) is not int
        or not 0 <= task_calls < policy["max_calls_per_task"]
        or any(
            type(count) is not int or not 0 <= count < policy["max_concurrency"]
            for count in (tenant_in_flight, provider_in_flight)
        )
    ):
        raise ValueError
    price = policy["pricing"]
    amounts = {
        "tokens": 0,
        "model_calls": 0,
        "tool_calls": 1,
        "cost_microunits": credits * price["max_credit_price_microunits"],
    }
    request = validate_budget_request({**reservation, "amounts": amounts})
    deadline = _timestamp(request["deadline"])
    start = _timestamp(now)
    latest = (start[0] + min(duration, policy["deadline_seconds"]), start[1])
    if not start < deadline <= min(latest, _timestamp(price["valid_until"])):
        raise ValueError
    return request


def prepare_passive_read(
    *,
    admission: dict[str, Any],
    tool: str,
    tool_id: str,
    policy_sha256: str,
    reservation: dict[str, Any],
    task_calls: int,
    tenant_in_flight: int,
    provider_in_flight: int,
) -> dict[str, Any]:
    """Price one attempt using the maximum qualified arguments, without reserving.

    The transaction owner supplies the authenticated request identity, envelope
    and counters, including previous attempts and unresolved usage. It must
    serialize and recheck them when acquiring the actual hold.
    """
    try:
        policy = _direct_policy(admission, tool, tool_id, policy_sha256)
        return _priced_attempt(
            policy=policy,
            now=admission["now"],
            reservation=reservation,
            credits=policy["pricing"]["direct_credit_ceilings"][tool],
            duration=policy["deadline_seconds"],
            task_calls=task_calls,
            tenant_in_flight=tenant_in_flight,
            provider_in_flight=provider_in_flight,
        )
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid passive read reservation") from None
