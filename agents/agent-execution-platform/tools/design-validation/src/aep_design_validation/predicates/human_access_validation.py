"""Read-only human-access contract oracles over synthetic observations, not auth code."""

from copy import deepcopy


def authorization_errors(case, catalog):
    """Compute grant eligibility from supplied memberships and independent boundaries."""
    errors = set()
    if len({case["session_tenant"], case["resource_tenant"], case["path_tenant"]}) != 1:
        errors.add("IAM_TENANT")
    if len({case["requested_project"], case["resource_project"]}) != 1:
        errors.add("IAM_PROJECT")
    metadata_permissions = {
        "project.lifecycle.manage",
        "project.view",
        "project.access.manage",
        "project.audit.read",
        "tenant.projects.manage",
    }
    if case["project_status"] != "active" and case["permission"] not in metadata_permissions:
        errors.add("IAM_PROJECT_SUSPENDED")
    if case["observed_project_revision"] != case["current_project_revision"]:
        errors.add("IAM_STALE_PROJECT_AUTHORITY")
    if case["user_status"] != "enabled" or case["tenant_status"] != "enabled":
        errors.add("IAM_SUSPENDED")
    if not case["validated_at"] <= case["now"] < case["expires_at"]:
        errors.add("IAM_FRESHNESS")
    if case["expires_at"] > min(case["validated_at"] + 3600, case["token_expires_at"]):
        errors.add("IAM_FRESHNESS")
    roles = {role["role_id"]: role for role in catalog["builtin_roles"]}
    for role in case.get("custom_roles", []):
        allowed = {
            p["key"]
            for p in catalog["permissions"]
            if p["custom_assignable"] and p["scope"] == role["scope"]
        }
        if (
            role["tenant_id"] != case["session_tenant"]
            or role["role_id"] in roles
            or not set(role["permissions"]) <= allowed
        ):
            errors.add("IAM_ROLE_SCOPE")
            continue
        roles[role["role_id"]] = dict(role, assignable_scopes=[role["scope"]])
    permissions = set()
    for group in case["groups"]:
        if group["tenant_id"] != case["session_tenant"]:
            errors.add("IAM_TENANT")
            continue
        if case["user_id"] not in group["members"]:
            continue
        for assignment in case["assignments"]:
            if assignment["group_id"] != group["group_id"]:
                continue
            role = roles.get(assignment["role_id"])
            scope = assignment["scope"]
            if (
                assignment["tenant_id"] != case["session_tenant"]
                or role is None
                or scope["kind"] not in role["assignable_scopes"]
                or (
                    group["owner_project"] is not None
                    and group["owner_project"] != scope["application_project_id"]
                )
            ):
                errors.add("IAM_ROLE_SCOPE")
            elif scope["kind"] == "tenant" or (
                scope["application_project_id"] == case["requested_project"]
            ):
                permissions.update(role["permissions"])
    if case["permission"] not in permissions:
        errors.add("IAM_NO_GRANT")
    if not all(case[key] for key in ["object_allowed", "source_allowed", "policy_allowed"]):
        errors.add("IAM_RESOURCE_POLICY")
    if case["observed_authorization_revision"] != case["current_authorization_revision"]:
        errors.add("IAM_STALE_AUTHORITY")
    return sorted(errors)


def jit_result(case, _catalog):
    """Resolve synthetic verified identity tuples; never validate actual tokens."""
    errors = set()
    if (
        not case["token_verified"]
        or case["issuer"] != case["configured_issuer"]
        or (
            case["provider_kind"] == "entra"
            and case["token_directory"] != case["configured_directory"]
        )
    ):
        errors.add("IAM_LOGIN_IDENTITY")
    if case["purpose"] != "login":
        errors.add("IAM_LOGIN_PURPOSE")
    key = [case[k] for k in ["tenant_id", "provider_id", "issuer", "subject"]]
    existing = next((u for u in case["existing"] if u["key"] == key), None)
    expected = existing or {
        "key": key,
        "user_id": case["new_user_id"],
        "status": "enabled",
        "groups": [],
    }
    if errors:
        if case["observed_user"] is not None:
            errors.add("IAM_INVALID_LOGIN_WRITE")
    elif case["observed_user"] != expected:
        errors.add("IAM_JIT_IDENTITY_OR_GRANT")
    if case["duplicate_rows"]:
        errors.add("IAM_JIT_DUPLICATE")
    return sorted(errors)


def sensitive_authentication_errors(case, catalog):
    """Check synthetic proof observations, not tokens, passwords or MFA cryptography."""
    errors = set()
    proof = case["proof"]
    bindings = [
        "principal_id",
        "tenant_id",
        "session_id",
        "provider_id",
        "provider_revision",
        "authorization_revision",
        "recovery_generation",
    ]
    if any(proof[key] != case["current"][key] for key in bindings):
        errors.add("IAM_SENSITIVE_BINDING")
    if (
        proof["purpose"] != "sensitive_reauthentication"
        or not case["transaction_bound"]
        or not case["transaction_consumed_once"]
        or not case["current_session_valid"]
    ):
        errors.add("IAM_SENSITIVE_CEREMONY")
    authenticated = proof["authenticated_at"]
    verified = proof["verified_at"]
    started = proof["transaction_started_at"]
    now = case["now"]
    window = catalog["defaults"]["sensitive_reauthentication_seconds"]
    skew = catalog["defaults"]["sensitive_authentication_clock_skew_seconds"]
    numeric = all(
        type(value) in {int, float}
        for value in [authenticated, verified, started, now, proof["expires_at"]]
    )
    if (
        not numeric
        or not started <= verified <= now
        or verified - started >= catalog["defaults"]["login_transaction_seconds"]
        or not started - skew <= authenticated <= verified + skew
        or now - authenticated >= window
        or not now
        < proof["expires_at"]
        <= min(authenticated + window, verified + window, case["session_expires_at"])
    ):
        errors.add("IAM_SENSITIVE_FRESHNESS")
    if proof["evidence_kind"] == "oidc_auth_time":
        if (
            not case["signed_auth_time_verified"]
            or not case["forced_reauthentication"]
            or case["source_purpose"] != "sensitive_reauthentication"
            or case["pairing_requested"]
        ):
            errors.add("IAM_SENSITIVE_EVIDENCE")
    elif proof["evidence_kind"] == "local_password_totp":
        if (
            not case["password_verified"]
            or not case["totp_verified"]
            or case["recovery_only"]
            or proof["tenant_id"] is not None
            or proof["provider_id"] is not None
            or proof["provider_revision"] is not None
        ):
            errors.add("IAM_SENSITIVE_EVIDENCE")
    else:
        errors.add("IAM_SENSITIVE_EVIDENCE")
    return sorted(errors)


def federation_setup_errors(case, _catalog):
    """Evaluate synthetic onboarding observations, never perform OIDC or database writes."""
    errors = set()
    before, candidate = case["before"], case["candidate"]
    if not case["profile_approved"] or candidate["issuer"] != case["profile_issuer"]:
        errors.add("IAM_PROVIDER_PROFILE")
    if not case["identity_namespace_unchanged"]:
        errors.add("IAM_IDENTITY_REPLACEMENT")
    if case["action"] == "revise":
        if any(
            before[key] != candidate[key] for key in ["issuer", "provider_kind", "directory_id"]
        ):
            errors.add("IAM_IDENTITY_REPLACEMENT")
        if before["first_activated_at"] is not None and (
            before["client_id"] != candidate["client_id"]
            or before["first_activated_at"] != candidate["first_activated_at"]
        ):
            errors.add("IAM_IDENTITY_REPLACEMENT")
        if before != candidate and not case["test_invalidated"]:
            errors.add("IAM_DRAFT_TEST_INVALIDATION")
    incomplete = candidate["client_id"] is None
    if incomplete and (
        candidate["state"] != "draft"
        or candidate["active_revision"] is not None
        or candidate["first_activated_at"] is not None
        or candidate["test_receipt_id"] is not None
    ):
        errors.add("IAM_INCOMPLETE_STATE")
    if incomplete and case["action"] not in {"reserve", "revise"}:
        errors.add("IAM_INCOMPLETE_CONNECTION")
    if incomplete and case["provider_contacted"]:
        errors.add("IAM_INCOMPLETE_NETWORK")
    if case["action"] in {"test", "activate"} and (
        not case["credential_ready"] or not case["provider_qualified"]
    ):
        errors.add("IAM_FEDERATION_NOT_READY")
    if case["callback"] != case["origin"] + "/auth/callback/" + case["connection_id"]:
        errors.add("IAM_CALLBACK_RESERVATION")
    return sorted(errors)


def federation_credential_errors(case, _catalog):
    """Check declared credential evidence; these booleans are not a crypto implementation."""
    errors = set()
    if case["body_bytes"] > 65536:
        errors.add("IAM_CREDENTIAL_SIZE")
    method = case["method"]
    if method == "certificate":
        if case["profile_method"] != "private_key_jwt":
            errors.add("IAM_CREDENTIAL_METHOD")
        if not all(
            case[key]
            for key in [
                "certificate_parsed",
                "private_key_parsed",
                "key_matches",
                "assertion_algorithm_allowed",
            ]
        ):
            errors.add("IAM_CERTIFICATE_INVALID")
        if not case["not_before"] <= case["now"] < case["not_after"]:
            errors.add("IAM_CERTIFICATE_VALIDITY")
        if (
            case["expires_at"] != case["not_after"]
            or case["expires_at_source"] != "certificate"
            or case["certificate_sha256"] != case["derived_certificate_sha256"]
        ):
            errors.add("IAM_CREDENTIAL_PROVENANCE")
    elif method == "client_secret":
        if case["profile_method"] not in {"client_secret_basic", "client_secret_post"}:
            errors.add("IAM_CREDENTIAL_METHOD")
        if not case["secret_allowed"]:
            errors.add("IAM_CREDENTIAL_POLICY")
        if case["declared_expires_at"] <= case["now"]:
            errors.add("IAM_SECRET_EXPIRY")
        if (
            case["expires_at"] != case["declared_expires_at"]
            or case["expires_at_source"] != "administrator"
            or case["certificate_sha256"] is not None
        ):
            errors.add("IAM_CREDENTIAL_PROVENANCE")
    else:
        errors.add("IAM_CREDENTIAL_METHOD")
    if not case["protected_custody_only"] or case["raw_retry_or_audit"]:
        errors.add("IAM_SECRET_LEAK")
    if case["ambiguous_response"] and case["blind_resubmission"]:
        errors.add("IAM_CREDENTIAL_RECONCILIATION")
    return sorted(errors)


def federation_errors(case, catalog):
    """Test receipt/candidate comparison with no real provider or credential operations."""
    errors = set()
    keys = [
        "tenant_id",
        "provider_id",
        "administrator_id",
        "administrator_session_id",
        "draft_digest",
        "credential_generation",
        "recovery_generation",
        "issuer",
        "client_id",
        "provider_profile_id",
        "metadata_digest",
    ]
    if any(case["receipt"][key] != case["candidate"][key] for key in keys):
        errors.add("IAM_TEST_BINDING")
    if case["receipt"]["state"] != "passed" or case["now"] >= case["receipt"]["expires_at"]:
        errors.add("IAM_TEST_EXPIRED_OR_USED")
    if case["expected_revision"] != case["current_revision"]:
        errors.add("IAM_FEDERATION_STALE")
    if case["expected_active_revision"] != case["current_active_revision"]:
        errors.add("IAM_ACTIVE_HEAD_STALE")
    if not case["administrator_current"]:
        errors.add("IAM_ADMIN_AUTHORITY")
    authentication = dict(case["authentication"], now=case["now"])
    errors.update(sensitive_authentication_errors(authentication, catalog))
    current = authentication["current"]
    if (
        current["principal_id"] != case["candidate"]["administrator_id"]
        or current["session_id"] != case["candidate"]["administrator_session_id"]
        or current["recovery_generation"] != case["candidate"]["recovery_generation"]
        or (
            authentication["proof"]["evidence_kind"] == "oidc_auth_time"
            and current["tenant_id"] != case["candidate"]["tenant_id"]
        )
    ):
        errors.add("IAM_SENSITIVE_ACTOR")
    if (
        case["callback_created_user"]
        or case["callback_granted_role"]
        or case["callback_replaced_admin_session"]
    ):
        errors.add("IAM_TEST_SIDE_EFFECT")
    if any(count > 1 for count in case["active_revisions_by_connection"].values()):
        errors.add("IAM_MULTIPLE_ACTIVE_REVISIONS")
    if (
        sum(count > 0 for count in case["active_revisions_by_connection"].values())
        > catalog["defaults"]["max_active_connections_per_tenant"]
    ):
        errors.add("IAM_CONNECTION_LIMIT")
    if case["provider_host"] not in case["approved_provider_hosts"]:
        errors.add("IAM_PROVIDER_HOST")
    if case["scopes"] != ["openid", "profile", "email"]:
        errors.add("IAM_PROVIDER_SCOPE")
    if case["secret_in_database_or_logs"]:
        errors.add("IAM_SECRET_LEAK")
    if errors and case["active_head_after"] != case["active_head_before"]:
        errors.add("IAM_FAILED_ACTIVATION_CHANGED_HEAD")
    return sorted(errors)


def grant_errors(case, catalog):
    """Check candidate grants and serialized administration observations."""
    errors = set()
    custom = {p["key"] for p in catalog["permissions"] if p["custom_assignable"]}
    if not set(case["custom_permissions"]) <= custom:
        errors.add("IAM_CUSTOM_ESCALATION")
    if case["direct_user_roles"] or case["nested_groups"]:
        errors.add("IAM_NONCANONICAL_GRANT")
    if case["group_tenant"] != case["user_tenant"]:
        errors.add("IAM_TENANT")
    if not case["actor_is_tenant_admin"]:
        errors.add("IAM_ADMIN_AUTHORITY")
    if case["expected_revision"] != case["current_revision"]:
        errors.add("IAM_GRANT_STALE")
    if case["remaining_usable_admins"] == 0 and not case["qualified_local_recovery"]:
        errors.add("IAM_LAST_ADMIN")
    if case["platform_change"] and case["remaining_local_operators"] == 0:
        errors.add("IAM_LAST_LOCAL_OPERATOR")
    return sorted(errors)


def work_errors(case, _catalog):
    """Check synthetic applied-work observations, not admission/replay implementation."""
    errors = set()
    fresh = case["now"] < case["lease_expires_at"] and case["user_enabled"]
    if case["new_human_dispatch"] and (not fresh or not case["current_permission"]):
        errors.add("IAM_DISPATCH_FENCED")
    if case["resume"]:
        if case["authorization_state"] != "authorization_required":
            errors.add("IAM_RESUME_NOT_BLOCKED")
        if not fresh or not case["current_permission"] or not case["explicit_command"]:
            errors.add("IAM_RESUME_AUTHORITY")
        if case["resuming_user"] != case["initiating_user"]:
            errors.add("IAM_RESUME_PRINCIPAL")
        if (
            case["expected_block_revision"] != case["block_revision"]
            or case["expected_objective_revision"] != case["objective_revision"]
            or case["expected_cancellation_generation"] != case["cancellation_generation"]
            or not case["current_run_binding"]
        ):
            errors.add("IAM_RESUME_STALE")
        if case["pending_resume_claims"] != 1 or case["successor_epochs"] != 1:
            errors.add("IAM_RESUME_DUPLICATE")
        if not case["receipt_origin_preserved"]:
            errors.add("IAM_RESUME_RECEIPT")
        if case["terminal"] or case["deadline_exhausted"] or case["budget_reset"]:
            errors.add("IAM_RESURRECTION")
        if (
            not case["effects_reconciled"]
            or not case["new_execution_epoch"]
            or not case["old_writers_quiescent"]
        ):
            errors.add("IAM_RESUME_UNSAFE")
    if case["service_cleanup"] and not case["independent_service_grant"]:
        errors.add("IAM_SERVICE_AUTHORITY")
    if case["renewal_source"] not in {"none", "fresh_code"}:
        errors.add("IAM_CACHED_RENEWAL")
    return sorted(errors)


def recovery_errors(case, _catalog):
    """Compare supplied replay state with an independently supplied denial high water."""
    errors = set()
    complete = case["journal_sequences"] == list(range(1, case["required_high_water"] + 1))
    if not complete and not case["quarantined"]:
        errors.add("IAM_RECOVERY_GAP")
    if set(case["restored_enabled_ids"]) & set(case["denied_ids"]):
        errors.add("IAM_DENIAL_RESURRECTED")
    if case["old_sessions_valid"] or case["old_test_receipts_valid"]:
        errors.add("IAM_RECOVERY_STALE_AUTH")
    if case["git_overwrote_identity_head"]:
        errors.add("IAM_COMPETING_AUTHORITY")
    return sorted(errors)


def local_errors(case, _catalog):
    """Check declared ceremony/login outcomes; never implement password or MFA crypto."""
    errors = set()
    if case["admin_session_issued"] and not all(
        case[key]
        for key in [
            "password_verified",
            "mfa_verified",
            "enrollment_complete",
            "browser_bound",
            "origin_csrf_valid",
        ]
    ):
        errors.add("IAM_LOCAL_FACTOR_BYPASS")
    if case["admin_session_issued"] and (case["recovery_only"] or case["challenge_replayed"]):
        errors.add("IAM_LOCAL_RESTRICTED_SESSION")
    if case["bootstrap_reused"] or case["plaintext_verifier_store"]:
        errors.add("IAM_LOCAL_CUSTODY")
    return sorted(errors)


def channel_errors(case, _catalog):
    """Require independent channel and portal proofs before mapping a human subject."""
    errors = set()
    if case["activate"] and not all(
        case[key]
        for key in [
            "signed_initial_event",
            "fresh_portal_identity",
            "portal_confirmation",
            "signed_final_confirmation",
            "same_channel_subject",
            "same_tenant",
            "same_browser_transaction",
            "expected_revision",
            "unexpired",
            "unused",
        ]
    ):
        errors.add("IAM_CHANNEL_PROOF")
    if case["activate"] and (case["conflicting_link"] or case["email_mapping"]):
        errors.add("IAM_CHANNEL_IDENTITY")
    if case["dispatch"] and not all(
        case[key]
        for key in ["active_link", "fresh_portal_identity", "current_permission", "user_enabled"]
    ):
        errors.add("IAM_CHANNEL_DISPATCH")
    if case["pairing_granted_role"] or case["message_renewed_identity"]:
        errors.add("IAM_CHANNEL_ESCALATION")
    return sorted(errors)


def receipt_errors(case, catalog):
    """Resolve receipt access from trusted command origin, not generic case access."""
    errors = set()
    origins = {entry["operation_id"]: entry for entry in catalog["api_operations"]}
    origin = origins.get(case["stored_origin"])
    if (
        not origin
        or not origin["permissions"]
        or origin["method"] not in {"post", "put", "patch", "delete"}
    ):
        errors.add("IAM_RECEIPT_ORIGIN")
    elif origin["permission_match"] == "all":
        if not set(origin["permissions"]) <= set(case["current_permissions"]):
            errors.add("IAM_RECEIPT_PERMISSION")
    elif not set(origin["permissions"]) & set(case["current_permissions"]):
        errors.add("IAM_RECEIPT_PERMISSION")
    if not all(
        case[key]
        for key in [
            "original_actor",
            "same_tenant",
            "same_project",
            "current_identity",
            "source_object_allowed",
            "origin_policy_allowed",
        ]
    ):
        errors.add("IAM_RECEIPT_BOUNDARY")
    return sorted(errors)


EVALUATORS = {
    "authorization": authorization_errors,
    "jit": jit_result,
    "sensitive_authentication": sensitive_authentication_errors,
    "federation": federation_errors,
    "grants": grant_errors,
    "work": work_errors,
    "recovery": recovery_errors,
    "local": local_errors,
    "channel": channel_errors,
    "receipt": receipt_errors,
    "federation_setup": federation_setup_errors,
    "federation_credential": federation_credential_errors,
}


def validate_human_access(load, check, domain):
    """Validate catalog, typed surface wiring and exact synthetic failure controls."""
    catalog = load("human-access.json")
    permissions = catalog["permissions"]
    keys = {p["key"] for p in permissions}
    check(len(keys) == len(permissions), "Human permission catalog duplicate")
    roles = catalog["builtin_roles"]
    check(len({r["role_id"] for r in roles}) == len(roles), "Distinct built-in human roles")
    for role in roles:
        check(set(role["permissions"]) <= keys, "Unknown human role permission")
        check(
            role["assignable_scopes"] == ([] if role["scope"] == "platform" else [role["scope"]]),
            "Human role scope ceiling",
        )
    custom = {p["key"] for p in permissions if p["custom_assignable"]}
    check(
        not custom & {"tenant.access.manage", "tenant.federation.manage"}
        and not any(p.startswith("platform.") for p in custom),
        "Custom administration escalation",
    )
    definitions = domain["$defs"]
    enum = definitions["AccessRoleCreate"]["properties"]["permissions"]["items"]["enum"]
    check(set(enum) == custom, "Custom human permission schema/catalog drift")
    check(
        "oidc" not in definitions["ServiceBinding"]["properties"]["kind"]["enum"],
        "Competing global OIDC binding",
    )
    session = definitions["SessionView"]["properties"]
    check(
        {"governance_permissions", "project_permissions", "identity_provider_id"} <= session.keys()
        and "effective_permissions" not in session
        and "capabilities" not in session,
        "Canonical session permission projection",
    )
    credential = definitions["FederationCredentialSubmission"]
    check(
        "properties" not in credential and len(credential["oneOf"]) == 2,
        "Federation has one strict credential union and no legacy blob",
    )
    for branch in credential["oneOf"]:
        fields = branch["properties"]
        method = fields["method"]["const"]
        sensitive = (
            {"certificate_pem", "private_key_pem"} if method == "certificate" else {"client_secret"}
        )
        check(
            all(fields[name]["writeOnly"] for name in sensitive)
            and branch["additionalProperties"] is False
            and "secret_value" not in fields,
            "Human federation credential variant must be strict and write-only",
        )
    api = load("openapi.json")
    listed = {entry["operation_id"] for entry in catalog["api_operations"]}
    check(len(listed) == len(catalog["api_operations"]), "Human operation catalog duplicates")
    for methods in api["paths"].values():
        for method, operation in methods.items():
            if method in {"get", "post", "put", "patch", "delete"} and operation.get(
                "security"
            ) == [{"session": []}]:
                check(operation["operationId"] in listed, "Unmapped human operation")
    for entry in catalog["api_operations"]:
        operation = api["paths"].get(entry["path"], {}).get(entry["method"], {})
        check(operation.get("operationId") == entry["operation_id"], "Human operation identity")
        check(
            operation.get("x-access-permissions") == entry["permissions"]
            and operation.get("x-access-match") == entry["permission_match"]
            and operation.get("x-access-scope") == entry["scope"],
            "Human route permission binding",
        )
        check(
            set(entry["permissions"]) <= keys
            and entry["permission_match"] in {"all", "any", "originating_operation"},
            "Human route unknown permission or match mode",
        )
        dynamic_receipt = (
            entry["operation_id"] in catalog["originating_operation_receipts"]
            and entry["permission_match"] == "originating_operation"
        )
        check(
            bool(entry["permissions"])
            or entry["scope"] in {"self", "preauthentication"}
            or dynamic_receipt,
            "Business operation without human permission",
        )
        check(
            entry["permission_match"] != "originating_operation" or dynamic_receipt,
            "Unknown originating-operation authorization",
        )
        if entry["scope"] == "self":
            check(
                entry["operation_id"]
                in {
                    "get_session_bootstrap",
                    "auth_logout",
                    "list_own_channel_links",
                    "confirm_own_channel_link",
                    "revoke_own_channel_link",
                    "get_slack_project_selection",
                },
                "Unknown self-only exception",
            )
        if entry["scope"] != "preauthentication" and not entry["path"].endswith("/callback"):
            asa_operations = set(
                api.get("x-asa-service-boundary", {}).get("allowed_operations", [])
            )
            expected_security = (
                [{"session": []}, {"workload": []}]
                if entry["operation_id"] in asa_operations
                else [{"session": []}]
            )
            check(operation.get("security") == expected_security, "Human route session boundary")
        if entry["operation_id"] == "check_project_model_catalog":
            # This command selects already-staged material; it does not ingest
            # a secret merely because its route is beneath /credentials.
            command = definitions["ProjectModelCatalogCheck"]
            fields = {"expected_revision", "candidate_digest", "credential_operation_id"}
            check(
                entry["method"] == "post"
                and entry["path"].endswith("/credentials/catalog-checks")
                and operation.get("x-idempotency") == "API-IDEMPOTENCY"
                and operation.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema")
                == {"$ref": "schemas/domain.schema.json#/$defs/ProjectModelCatalogCheck"}
                and command.get("additionalProperties") is False
                and set(command.get("properties", {})) == fields
                and set(command.get("required", [])) == fields,
                "Catalog observation metadata command boundary",
            )
        elif "/credentials" in entry["path"] and entry["method"] not in {"get", "head", "options"}:
            check(
                operation.get("x-idempotency") == "CREDENTIAL-INGEST-METADATA-ONLY",
                "Human secret ingestion persistence",
            )
    platform_prefix = "/v1/platform/tenants/{tenant_id}/identity-providers"
    for suffix in [
        "",
        "/{id}",
        "/{id}/draft",
        "/{id}/credentials",
        "/{id}/test",
        "/{id}/activate",
        "/{id}/disable",
    ]:
        check(platform_prefix + suffix in api["paths"], "Platform federation recovery gap")
    fixtures = load("fixtures/human-access.json")
    for family, group in fixtures["families"].items():
        for fixture in group["cases"]:
            state = deepcopy(group["base"])
            for mutation in fixture.get("mutations", []):
                target = state
                for key in mutation["path"][:-1]:
                    target = target[key]
                target[mutation["path"][-1]] = mutation["value"]
            errors = EVALUATORS[family](state, catalog)
            check(
                errors == fixture["expected_codes"],
                f"Human access {family}/{fixture['name']}: {errors}",
            )
