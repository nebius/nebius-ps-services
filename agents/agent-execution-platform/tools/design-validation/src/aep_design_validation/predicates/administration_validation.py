"""Read-only synthetic administration predicates; no runtime or provider verification."""

from copy import deepcopy
from pathlib import PurePosixPath


def availability_transition(case):
    """Model one atomic command against supplied authoritative observations."""
    current, command = case["current"], case["command"]
    errors = set()
    if command["expected_generation"] != current["generation"]:
        errors.add("ADM_STALE_GENERATION")
    if any(
        command["expected_" + key] != case["active"][key]
        for key in ["definition_digest", "configuration_digest"]
    ):
        errors.add("ADM_STALE_DEFINITION")
    if command["stable_key"] != current["stable_key"]:
        errors.add("ADM_IDENTITY")
    if not case["recovery_history_complete"]:
        errors.add("ADM_RECOVERY_UNCERTAIN")
    if command["enabled"] and case["blockers"]:
        errors.add("ADM_ENABLE_BLOCKED")
    result = deepcopy(current)
    if not errors:
        result.update(enabled=command["enabled"], generation=current["generation"] + 1)
    return sorted(errors), result


def credential_errors(case):
    """Check a proposed promotion against independent synthetic version observations."""
    errors = set()
    if case["target_generation"] <= case["active_credential_generation"]:
        errors.add("ADM_CREDENTIAL_GENERATION")
    if case["staged_secret_ref"] == case["active_secret_ref"]:
        errors.add("ADM_CREDENTIAL_OVERWRITE")
    if case["observed_generations"] != case["expected_generations"]:
        errors.add("ADM_PROMOTION_FENCED")
    if case["verified_subject"] != case["expected_subject"]:
        errors.add("ADM_IDENTITY")
    if not set(case["granted_scopes"]) <= set(case["scope_ceiling"]):
        errors.add("ADM_SCOPE_EXPANSION")
    if case["verification_state"] != "verified" or case["secret_state"] != "durable":
        errors.add("ADM_UNVERIFIED_CREDENTIAL")
    if case["promoted_secret_ref"] is not None and (
        case["promoted_secret_ref"] != case["staged_secret_ref"]
        or case["promoted_credential_generation"] != case["target_generation"]
    ):
        errors.add("ADM_PROMOTION_BINDING")
    if case["promoted_secret_ref"] is None and case["promoted_credential_generation"] is not None:
        errors.add("ADM_PROMOTION_BINDING")
    if case["consumer_secret_ref"] not in [case["active_secret_ref"], case["promoted_secret_ref"]]:
        errors.add("ADM_UNPROMOTED_CONSUMER")
    if case["persisted_sensitive_fields"]:
        errors.add("ADM_SECRET_LEAK")
    return sorted(errors)


def oauth_errors(case):
    """Compare synthetic callback bindings; this does not implement OAuth or crypto."""
    errors = set()
    if case["callback_binding"] != case["attempt_binding"]:
        errors.add("ADM_OAUTH_BINDING")
    if case["attempt_state"] != "pending" or case["now"] >= case["expires_at"]:
        errors.add("ADM_OAUTH_REPLAY_EXPIRED")
    if case["pkce_method"] != "S256":
        errors.add("ADM_OAUTH_PKCE")
    if case["provider_identity"] != case["expected_identity"]:
        errors.add("ADM_IDENTITY")
    if not set(case["provider_scopes"]) <= set(case["approved_scopes"]):
        errors.add("ADM_SCOPE_EXPANSION")
    if not set(case["contacted_destinations"]) <= set(case["approved_destinations"]):
        errors.add("ADM_DESTINATION")
    if case["exchange_outcome"] == "unknown" and case["exchange_count"] != 1:
        errors.add("ADM_OAUTH_AMBIGUOUS_REPLAY")
    return sorted(errors)


def renewal_errors(case):
    """A lease timeout cannot prove a provider exchange safe to repeat."""
    errors = set()
    if case["new_exchange"]:
        if not case["renewable_grant"]:
            errors.add("ADM_REFRESH_UNSUPPORTED")
        if case["prior_worker_state"] != "stopped" or case["prior_request_state"] != "settled":
            errors.add("ADM_REFRESH_NOT_QUIESCENT")
        if case["prior_outcome"] == "unknown":
            errors.add("ADM_REFRESH_AMBIGUOUS")
        if case["expected_authorization_generation"] != case["authorization_generation"]:
            errors.add("ADM_PROMOTION_FENCED")
    return sorted(errors)


def anonymous_errors(case):
    """Validate a supplied synthetic trace, never claim to observe real network traffic."""
    errors = set()
    if (
        case["identity_id"] is not None
        or case["secret_refs"]
        or case["credential_generation"] is not None
    ):
        errors.add("ADM_ANONYMOUS_BINDING")
    headers = {key.lower() for key in case["outbound_headers"]}
    if (
        case["credential_lookups"]
        or headers & {"authorization", "cookie", "proxy-authorization"}
        or case["client_certificate"]
    ):
        errors.add("ADM_ANONYMOUS_CREDENTIAL_ACCESS")
    if not case["internal_gateway_authenticated"]:
        errors.add("ADM_INTERNAL_AUTH")
    return sorted(errors)


def inventory_errors(case):
    """Verify all known IDs and honest discovery state in a synthetic full-page projection."""
    errors = set()
    known = (
        set(case["release_ids"])
        | set(case["submission_ids"])
        | set(case["retained_ids"])
        | set(case["observed_ids"])
    )
    rows = case["rows"]
    if {row["id"] for row in rows} != known or len({row["id"] for row in rows}) != len(rows):
        errors.add("ADM_INVENTORY_COVERAGE")
    if case["discovery_state"] != "complete" and not case["incomplete_reason"]:
        errors.add("ADM_INVENTORY_INCOMPLETE")
    if case["requested_extra_scope"]:
        errors.add("ADM_DISCOVERY_ESCALATION")
    if any(row["available"] and row["admission"] != "admitted" for row in rows):
        errors.add("ADM_UNADMITTED_EXECUTION")
    return sorted(errors)


def recovery_errors(case):
    """Reconstruct state from supplied ordered journal, not an actual recovery system."""
    errors = set()
    entries = case["journal"]
    expected = list(range(case["journal_start"], case["high_water"] + 1))
    if [entry["generation"] for entry in entries] != expected:
        errors.add("ADM_RECOVERY_UNCERTAIN")
    latest = entries[-1] if entries else None
    if latest is None or case["restored"]["generation"] != case["high_water"]:
        errors.add("ADM_RECOVERY_STALE")
    elif case["restored"]["enabled"] != latest["enabled"]:
        errors.add("ADM_DISABLE_LOST")
    if case["restored"]["stable_key"] != case["original_stable_key"]:
        errors.add("ADM_IDENTITY")
    return sorted(errors)


def effect_errors(case):
    """Cross-check an intent and reported adapter behavior, not a live provider effect."""
    errors = set()
    if case["transport"] != "mcp":
        errors.add("ADM_EFFECT_TRANSPORT")
    if case["dispatch_binding"] != case["approved_binding"]:
        errors.add("ADM_EFFECT_BINDING")
    if case["requester_entitled"] is not True or case["audience_entitled"] is not True:
        errors.add("ADM_EFFECT_ENTITLEMENT")
    if case["operation"] == "confluence_update" and (
        case["expected_version"] is None
        or case["upstream_conditional_version"] != case["expected_version"]
    ):
        errors.add("ADM_PAGE_VERSION")
    if case["outcome"] == "unknown" and case["dispatch_attempts"] != 1:
        errors.add("ADM_EFFECT_DUPLICATE")
    if case["outcome"] == "unknown" and case["resolved_as"] not in [
        "unknown",
        "reconciliation_required",
    ]:
        errors.add("ADM_EFFECT_UNPROVEN")
    return sorted(errors)


def submission_errors(case):
    """Inspect declared synthetic entries; real admission also inspects actual bytes/modes."""
    errors = set()
    paths = [entry["path"] for entry in case["entries"]]
    if len(set(paths)) != len(paths) or "SKILL.md" not in paths:
        errors.add("ADM_PACKAGE_MANIFEST")
    for entry in case["entries"]:
        path = entry["path"]
        if (
            PurePosixPath(path).is_absolute()
            or ".." in path.split("/")
            or "\\" in path
            or "%" in path
            or any(part in {"", "."} for part in path.split("/"))
        ):
            errors.add("ADM_PACKAGE_PATH")
        if (
            entry["kind"] != "regular"
            or entry["executable"]
            or entry["content_type"] not in {"text", "image"}
        ):
            errors.add("ADM_PACKAGE_EXECUTABLE")
        if entry["bytes"] > case["max_file_bytes"] or len(path.split("/")) > case["max_depth"]:
            errors.add("ADM_PACKAGE_LIMIT")
    if (
        len(paths) > case["max_files"]
        or sum(e["bytes"] for e in case["entries"]) > case["max_expanded_bytes"]
    ):
        errors.add("ADM_PACKAGE_LIMIT")
    if case["upload_owner"] != case["requester"] or case["upload_state"] != "unclaimed":
        errors.add("ADM_UPLOAD_SCOPE")
    if case["publication"] == "public" and not case["explicit_publication_approval"]:
        errors.add("ADM_PRIVATE_PUBLICATION")
    if case["executed"] or case["credentials_sent"]:
        errors.add("ADM_QUARANTINE_BYPASS")
    return sorted(errors)


def enrollment_errors(case):
    """Exercise first-connection ordering from absence using explicit synthetic observations."""
    errors = set()
    if case["reserved_secret_ref"] is not None or case["reservation_network_calls"]:
        errors.add("ADM_RESERVATION_AUTHORITY")
    if (
        not case["reserved_connection_id"]
        or case["reserved_connection_id"] != case["reviewed_connection_id"]
        or case["reserved_identity_binding"] != case["reviewed_identity_binding"]
    ):
        errors.add("ADM_ENROLLMENT_BINDING")
    if (
        case["review_state"] != "approved"
        or case["review_generation"] != case["current_desired_generation"]
        or not case["enrollment_before_authentication"]
    ):
        errors.add("ADM_ENROLLMENT_REVIEW")
    if case["activated_configuration_digest"] != case["reviewed_configuration_digest"]:
        errors.add("ADM_ENROLLMENT_ACTIVATION")
    return sorted(errors)


EVALUATORS = {
    "credential": credential_errors,
    "oauth": oauth_errors,
    "renewal": renewal_errors,
    "anonymous": anonymous_errors,
    "inventory": inventory_errors,
    "recovery": recovery_errors,
    "effect": effect_errors,
    "submission": submission_errors,
    "enrollment": enrollment_errors,
}


def validate_administration(load, check, domain):
    """Run exact-code fixtures and check integration wiring, without mutation or I/O effects."""
    fixtures = load("fixtures/administration.json")
    for family, group in fixtures["families"].items():
        for fixture in group["cases"]:
            case = deepcopy(group["base"])
            for mutation in fixture.get("mutations", []):
                target = case
                for key in mutation["path"][:-1]:
                    target = target[key]
                target[mutation["path"][-1]] = mutation["value"]
            if family == "availability":
                errors, result = availability_transition(case)
                check(result == fixture["expected_state"], "Admin transition " + fixture["name"])
            else:
                errors = EVALUATORS[family](case)
            check(errors == fixture["expected_codes"], "Admin semantics " + fixture["name"])
    definitions = domain["$defs"]
    check(
        "none" in definitions["IntegrationProfile"]["properties"]["auth_profile"]["enum"],
        "Explicit anonymous integration auth",
    )
    check(
        definitions["CredentialSubmission"]["properties"]["secret_value"]["writeOnly"],
        "Write-only credential request",
    )
    api = load("openapi.json")
    secret_route = api["paths"]["/v1/admin/connections/{id}/credentials"]["post"]
    check(
        secret_route["x-idempotency"] == "CREDENTIAL-INGEST-METADATA-ONLY",
        "Credential ingestion excludes generic body persistence",
    )
    check(
        "authentication_profiles" in definitions["RegistryBundle"]["required"],
        "Reviewed authentication profiles belong to signed registry",
    )
