"""Independent synthetic prompt-cache design checks; no product/provider execution."""

from copy import deepcopy

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def native_options(option):
    """Small exact mapping oracle; not a runtime adapter or a fallback path."""
    mode, ttl, wire = option["mode"], option["ttl"], option["wire_mode"]
    if (wire, mode, ttl) == ("provider_default", "automatic", "provider_managed"):
        return {}
    if wire == "openai_implicit" and mode == "automatic" and ttl in {"30m", "12h"}:
        return {"prompt_cache_options": {"mode": "implicit", "ttl": ttl}}
    if (wire, mode, ttl) == ("openai_bypass", "disabled", "none"):
        return {"prompt_cache_options": {"mode": "explicit"}}
    if wire == "anthropic_automatic" and mode == "automatic" and ttl in {"5m", "1h"}:
        return {"cache_control": {"type": "ephemeral", "ttl": ttl}}
    if (wire, mode, ttl) == ("anthropic_bypass", "disabled", "none"):
        return {}
    raise ValueError("unsupported native mode/lifetime")


def selection_errors(state):
    """Evaluate independent capability/policy/scope inputs, never UI claims."""
    errors = set()
    cap, policy, choice = state["capabilities"], state["policy"], state["choice"]
    if state["scope"] != state["authorized_scope"]:
        errors.add("PC_SCOPE")
    if cap["state"] == "not_applicable":
        if choice is not None or policy is not None:
            errors.add("PC_SELECTION")
        return errors
    if cap["state"] != "qualified" or not cap["qualification_record_id"]:
        errors.add("PC_QUALIFICATION")
        return errors
    if policy is None:
        return errors | {"PC_OPTIONS"}
    options = {item["option_id"]: item for item in cap["options"]}
    allowed = set(policy["allowed_option_ids"])
    if len(options) != len(cap["options"]) or not allowed <= options.keys():
        errors.add("PC_OPTIONS")
    if policy["default_option_id"] not in allowed:
        errors.add("PC_DEFAULT")
    selected = choice["option_id"] if choice else policy["default_option_id"]
    if selected not in allowed or selected not in options:
        errors.add("PC_SELECTION")
    if choice and (
        choice["capability_digest"] != cap["capability_digest"]
        or choice["policy_digest"] != state["policy_digest"]
    ):
        errors.add("PC_STALE")
    for ident in allowed & options.keys():
        option = options[ident]
        try:
            native_options(option)
        except ValueError:
            errors.add("PC_NATIVE_MAPPING")
        if option["mode"] == "disabled":
            if not cap["disable_supported"]:
                errors.add("PC_BYPASS_UNVERIFIED")
        else:
            if not policy["provider_caching_allowed"]:
                errors.add("PC_PROHIBITED")
            if (
                cap["cache_scope"] == "unknown"
                or cap["cache_scope"] not in policy["allowed_cache_scopes"]
            ):
                errors.add("PC_ISOLATION")
            ceiling = policy["max_retention_seconds"]
            if ceiling is not None and (
                cap["max_retention_seconds"] is None or cap["max_retention_seconds"] > ceiling
            ):
                errors.add("PC_RETENTION")
        if option["wire_mode"].startswith("anthropic_") and state["protocol"] != "messages":
            errors.add("PC_PROTOCOL")
        if option["wire_mode"].startswith("openai_") and state["protocol"] != "responses":
            errors.add("PC_PROTOCOL")
    return errors


def usage_errors(usage):
    """Check arithmetic separately from shape validation and provider assertions."""
    errors = set()
    parts = [
        usage[k]
        for k in ("uncached_input_tokens", "cache_read_input_tokens", "cache_write_input_tokens")
    ]
    writes = usage["cache_write_breakdown"]
    subtotal = sum(x["tokens"] for x in writes)
    total = usage["total_input_tokens"]
    if total is not None:
        known = sum(value for value in parts if value is not None)
        if parts[2] is None:
            known += subtotal
        if known > total or (all(value is not None for value in parts) and known != total):
            errors.add("PC_INPUT_ACCOUNTING")
    if len({x["billing_class"] for x in writes}) != len(writes):
        errors.add("PC_WRITE_CLASSES")
    count = usage["cache_write_input_tokens"]
    if count is not None and (
        subtotal > count or (usage["availability"] == "complete" and subtotal != count)
    ):
        errors.add("PC_WRITE_ACCOUNTING")
    return errors


def service_errors(state):
    """Check a service admission against independent owner/request/dispatch facts."""
    errors = set()
    record, request = state["admission"], state["request"]
    if any(
        record[k] != request[k]
        for k in ("binding", "request_id", "reservation_id", "model_profile_id", "input_digest")
    ):
        errors.add("PC_SERVICE_BINDING")
    if record["binding"]["authority_domain"] != state["authority_domain"]:
        errors.add("PC_SERVICE_OWNER")
    if record["profile_digest"] != state["admitted_profile_digest"]:
        errors.add("PC_SERVICE_PROFILE")
    if record["request_digest"] != state["request_digest"]:
        errors.add("PC_SERVICE_REQUEST")
    if record["prepared_request_digest"] != state["dispatched_request_digest"]:
        errors.add("PC_SIGNED_BODY")
    if record["caching"] != state["admitted_caching"]:
        errors.add("PC_PIN")
    if state["purpose"] == "embedding" and record["caching"] is not None:
        errors.add("PC_SERVICE_APPLICABILITY")
    if not state["current_authorized"]:
        errors.add("PC_REVOKED_CONTEXT")
    return errors


def execution_errors(state):
    """Compare independently supplied context, approval and accounting facts."""
    errors = set()
    if (
        state["reuse_claimed"]
        and state["current_history"][: len(state["previous_history"])] != state["previous_history"]
    ):
        errors.add("PC_PREFIX_MUTATION")
    if set(state["included_lineage"]) - set(state["authorized_lineage"]):
        errors.add("PC_REVOKED_CONTEXT")
    if state["prepared_option"] != state["pinned_option"]:
        errors.add("PC_PIN")
    if state["signed_body"] != state["dispatched_body"]:
        errors.add("PC_SIGNED_BODY")
    if state["window_input_count"] != state["full_input_count"]:
        errors.add("PC_CONTEXT_COUNT")
    worst_case = (
        state["full_input_count"] * max(state["base_rate"], state["write_rate"])
        + state["max_output_tokens"] * state["output_rate"]
    )
    if state["reserved_cost"] < worst_case:
        errors.add("PC_RESERVATION")
    errors.update(usage_errors(state["usage"]))
    authoritative_cost = (
        state["usage"]["provider_receipt_ref"] is not None
        and state["usage"]["billed_cost_microunits"] is not None
    )
    complete_priced = (
        state["usage"]["availability"] == "complete"
        and state["usage"]["pricing_revision"] is not None
        and state["usage"]["provider_receipt_ref"] is not None
        and state["all_rates_known"]
    )
    if state["settled"] and (
        usage_errors(state["usage"]) or not (authoritative_cost or complete_priced)
    ):
        errors.add("PC_UNKNOWN_SETTLEMENT")
    if state["released_no_charge"] and not state["authoritative_no_charge"]:
        errors.add("PC_NO_CHARGE")
    if state["retry_for_miss"] or state["provider_fallback"]:
        errors.add("PC_MISS_RETRY")
    return errors


def validate_prompt_cache(load, domain, check):
    """Validate changed contracts, fixture controls and end-to-end ownership links."""
    fixtures = load("fixtures/prompt-caching.json")
    definitions = domain["$defs"]
    for case in fixtures["schemas"]:
        validator = Draft202012Validator(
            {"$defs": definitions, "$ref": "#/$defs/" + case["definition"]},
            format_checker=FormatChecker(),
        )
        check(
            validator.is_valid(case["value"]) == case["valid"],
            "Prompt cache schema " + case["name"],
        )
    for family, evaluate in [
        ("selection", selection_errors),
        ("execution", execution_errors),
        ("service", service_errors),
    ]:
        group = fixtures[family]
        for case in group["cases"]:
            state = deepcopy(group["base"])
            for patch in case["patches"]:
                parent = state
                for key in patch["path"][:-1]:
                    parent = parent[key]
                parent[patch["path"][-1]] = deepcopy(patch["value"])
            check(
                evaluate(state) == set(case["errors"]),
                "Prompt cache " + family + " " + case["name"],
            )
    for case in fixtures["native_mappings"]:
        try:
            actual = native_options(case["option"])
            check(
                case["valid"] and actual == case["expected"], "Cache native mapping " + case["name"]
            )
        except ValueError:
            check(not case["valid"], "Cache native rejection " + case["name"])
    fields = {
        "ModelProfile": "cache_capabilities",
        "ProjectModelSettings": "cache_policy",
        "ModelSelection": "caching",
        "ProjectModelConfiguration": "cache_options",
        "ModelCatalogEntry": "cache_capabilities",
        "ResolvedModelSelection": "caching",
        "PreparedModelInput": "caching",
        "ModelReceipt": "usage",
    }
    for definition, field in fields.items():
        check(field in definitions[definition]["required"], "Cache required flow " + definition)
    check(
        "service_cache_policy" in definitions["ModelProfile"]["required"],
        "Service profile owns its cache policy",
    )
    check(
        "caching" in definitions["ServiceModelCacheAdmission"]["required"],
        "Service admission retains its immutable pin",
    )
    check(
        "usage_tokens" not in definitions["ModelReceipt"]["properties"],
        "One canonical usage contract",
    )
    check(
        definitions["ModelProfile"]["properties"]["protocol"]["enum"]
        == ["responses", "embeddings", "messages", "typed_scoring"],
        "Cache options cannot enable unqualified native protocols",
    )
    for name in ["ModelSelection", "ProjectModelSettings"]:
        check(
            "cache_options" not in definitions[name]["properties"],
            "No author-supplied cache projection",
        )
    required = {f"PC-{i:02}" for i in range(1, 13)}
    gate = next(x for x in load("compatibility.json")["gates"] if x["id"] == "Q-PROMPT-CACHE")
    protocol = next(x for x in load("protocols.json")["protocols"] if x["id"] == "PROMPT-CACHE")
    check(
        set(gate["acceptance_ids"]) == required == set(protocol["acceptance_ids"]),
        "Cache acceptance and protocol closure",
    )
    check(gate["status"] == "not-run", "Static cache checks are not live qualification")
