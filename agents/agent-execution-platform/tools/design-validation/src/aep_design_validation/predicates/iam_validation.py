"""Edition 1.29 static IAM contracts and synthetic observations, not runtime IAM."""

from copy import deepcopy

from ..schemas import validator as Draft202012Validator


def administration_errors(state):
    """Evaluate normalized trusted change observations and current scope/grants."""
    errors = set()
    categories = {
        "agent_settings": {"project.agents.manage"},
        "integration_settings": {"project.integrations.manage"},
        "model_settings": {"project.models.manage"},
        "credential_binding": {"project.credentials.manage"},
    }
    required = set()
    for change in state["changes"]:
        if change not in categories:
            errors.add("IAM_UNKNOWN_CHANGE")
        else:
            required.update(categories[change])
    if not required <= set(state["permissions"]):
        errors.add("IAM_MISSING_CATEGORY_GRANT")
    if state["scope"] != state["stored_scope"]:
        errors.add("IAM_SCOPE")
    if state["authorization_revision"] != state["current_authorization_revision"]:
        errors.add("IAM_STALE")
    if state["credential_destination"] != state["approved_destination"]:
        errors.add("IAM_CREDENTIAL_REDIRECT")
    if state["secret_in_response_or_history"]:
        errors.add("IAM_SECRET_DISCLOSURE")
    return sorted(errors)


def activation_errors(state):
    """Compare synthetic admission/proof observations at delayed boundaries."""
    errors = set()
    if not state["current_permission"] or state["suspended"]:
        errors.add("IAM_REVOKED")
    if state["scope"] != state["stored_scope"]:
        errors.add("IAM_SCOPE")
    if state["observed_revision"] != state["current_revision"]:
        errors.add("IAM_STALE")
    if state["action"] == "model_activation":
        if any(proof != state["candidate"] for proof in state["proofs"].values()):
            errors.add("IAM_PROOF_BINDING")
        if set(state["proofs"]) != {"validation", "probe", "review", "credential"}:
            errors.add("IAM_PROOF_MISSING")
        if not state["credential_authorizer_current"]:
            errors.add("IAM_CREDENTIAL_AUTHORITY")
        if not state["independent_review"] or not state["signed_activation_verified"]:
            errors.add("IAM_ACTIVATION_EVIDENCE")
        if not state["provider_profile_allowed"]:
            errors.add("IAM_PROVIDER_CEILING")
    if state["action"] == "restore" and not state["complete_denial_tail"]:
        errors.add("IAM_DENIAL_HISTORY")
    if errors and state["ordinary_work_dispatched"]:
        errors.add("IAM_DENIED_DISPATCH")
    return sorted(errors)


def _schema(domain, name):
    return Draft202012Validator({"$defs": domain["$defs"], "$ref": "#/$defs/" + name})


def validate_iam(load, check, domain):
    """Check all role branches, typed model payloads and guarded route wiring."""
    catalog = load("human-access.json")
    definitions = domain["$defs"]
    permissions = {p["key"]: p for p in catalog["permissions"]}
    roles = {r["role_id"]: r for r in catalog["builtin_roles"]}
    check(len(roles) == len(catalog["builtin_roles"]), "IAM unique built-in role IDs")
    check(
        not {"project.agent.manage", "project.runs.manage"} & permissions.keys(),
        "IAM retired omnibus permissions rejected",
    )
    check(
        set(definitions["AccessRole"]["properties"]["permissions"]["items"]["enum"])
        == permissions.keys(),
        "IAM complete AccessRole vocabulary",
    )
    governance = definitions["SessionView"]["properties"]["governance_permissions"]["items"]
    check(
        set(governance["enum"])
        == {k for k, p in permissions.items() if p["scope"] in {"platform", "tenant"}},
        "IAM governance projection cannot carry project grants",
    )
    project = definitions["SessionView"]["properties"]["project_permissions"]["anyOf"][0]
    check(
        set(project["properties"]["permissions"]["items"]["enum"])
        == {k for k, p in permissions.items() if p["scope"] == "project"},
        "IAM project projection vocabulary",
    )
    role_validator = _schema(domain, "AccessRole")
    for role in roles.values():
        record = {
            "tenant_id": None,
            "role_id": role["role_id"],
            "name": role["name"],
            "kind": "builtin",
            "scope": role["scope"],
            "permissions": role["permissions"],
            "revision": 1,
        }
        check(role_validator.is_valid(record), "IAM built-in roundtrip: " + role["role_id"])
        check(
            all(permissions[key]["scope"] == role["scope"] for key in role["permissions"]),
            "IAM built-in permission scope: " + role["role_id"],
        )
        mutated = deepcopy(record)
        mutated["permissions"] = []
        check(not role_validator.is_valid(mutated), "IAM immutable built-in definition")
    branches = next(
        b["then"]["oneOf"]
        for b in definitions["AccessRole"]["allOf"]
        if b.get("if", {}).get("properties", {}).get("kind", {}).get("const") == "builtin"
    )
    check(
        {b["properties"]["role_id"]["const"] for b in branches} == roles.keys(),
        "IAM built-in schema/catalog membership",
    )
    for key, permission in permissions.items():
        for scope in ["tenant", "project"]:
            allowed = permission["custom_assignable"] and permission["scope"] == scope
            record = {"name": "Synthetic scoped role", "permissions": [key], "scope": scope}
            for name in ["AccessRoleCreate", "AccessRoleUpdate"]:
                candidate = dict(record)
                if name == "AccessRoleUpdate":
                    candidate["expected_revision"] = 1
                check(
                    _schema(domain, name).is_valid(candidate) == allowed,
                    f"IAM custom scope: {name}/{scope}/{key}",
                )
            stored = dict(
                record, tenant_id="tenant-a", role_id="custom-a", kind="custom", revision=1
            )
            check(
                role_validator.is_valid(stored) == allowed,
                f"IAM stored custom scope: {scope}/{key}",
            )
    for permission in ["project.*", "project.agent.manage", "project.runs.manage"]:
        check(
            not _schema(domain, "AccessRoleCreate").is_valid(
                {"name": "Invalid role", "scope": "project", "permissions": [permission]}
            ),
            "IAM unknown/wildcard permission",
        )
    api = load("openapi.json")
    operations = {
        op["operationId"]: op
        for methods in api["paths"].values()
        for method, op in methods.items()
        if method in {"get", "post", "put", "patch", "delete"}
    }
    expected = {
        "create_project_run": ["project.runs.create", "project.models.use", "project.agents.read"],
        "steer_project_run": "project.runs.steer",
        "cancel_project_run": "project.runs.cancel",
        "list_project_extensions": "project.tools.read",
        "tenant_submit_connection_credential": "project.credentials.manage",
        "tenant_list_connections": "project.integrations.read",
        "tenant_create_connection": "project.integrations.manage",
    }
    for oid, permission in expected.items():
        permissions = permission if isinstance(permission, list) else [permission]
        check(
            operations[oid]["x-access-permissions"] == permissions, "IAM narrow operation: " + oid
        )
    receipt_ids = set(catalog["originating_operation_receipts"])
    check(
        {
            op["operationId"]
            for op in operations.values()
            if op.get("x-access-match") == "originating_operation"
        }
        == receipt_ids,
        "IAM finite origin receipt allowlist",
    )
    for entry in catalog["api_operations"]:
        operation = operations[entry["operation_id"]]
        if operation.get("x-authorization-protocol") == "IAM-ADMINISTRATION":
            check(operation["x-access-scope"] == "project", "IAM administration project scope")
    fixtures = load("fixtures/iam.json")
    for fixture in fixtures["schema_cases"]:
        valid = _schema(domain, fixture["definition"]).is_valid(fixture["value"])
        check(valid == fixture["valid"], "IAM schema: " + fixture["name"])
    for family, evaluator in [
        ("administration", administration_errors),
        ("activation", activation_errors),
    ]:
        group = fixtures[family]
        for fixture in group["cases"]:
            state = deepcopy(group["base"])
            state.update(fixture.get("overrides", {}))
            check(evaluator(state) == fixture["expected_codes"], f"IAM {family}: {fixture['name']}")
    for entry in catalog["api_operations"]:
        if "/model-configurations" not in entry["path"]:
            continue
        op = operations[entry["operation_id"]]
        suffix = entry["path"].rsplit("/", 1)[-1]
        expected_permissions = (
            []
            if entry["operation_id"] == "get_project_model_operation"
            else ["project.models.read"]
            if entry["method"] == "get"
            else ["project.credentials.manage"]
            if suffix in {"credentials", "disconnect"}
            else ["project.models.manage"]
        )
        check(
            op["x-access-permissions"] == expected_permissions,
            "IAM model operation permission: " + entry["operation_id"],
        )
        check(
            op["security"] == [{"session": []}] and op["x-access-scope"] == "project",
            "IAM model session/project boundary",
        )
        check(
            op["x-authorization-protocol"] == "PROJECT-MODEL-CONFIGURATION",
            "IAM model protocol owner",
        )
        if "202" in op["responses"]:
            check(
                op["x-status-operation"] == "get_project_model_operation",
                "IAM model durable status route",
            )
        if entry["path"].endswith("/credentials"):
            check(
                op["x-access-permissions"] == ["project.credentials.manage"]
                and op["x-idempotency"] == "CREDENTIAL-INGEST-METADATA-ONLY",
                "IAM model credential separation",
            )
    check(
        definitions["ProjectModelCredentialSubmission"]["properties"]["secret_value"]["writeOnly"],
        "IAM model credential write-only schema",
    )
