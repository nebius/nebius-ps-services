"""Synthetic ASA/AEP boundary observations; not authentication or API implementation."""

import hashlib
import json
from copy import deepcopy
from datetime import datetime

ASA_OPERATIONS = (
    "create_project_run",
    "get_project_run",
    "get_run_execution_snapshot",
    "list_run_task_groups",
    "list_run_group_tasks",
    "list_run_messages",
    "submit_run_input",
    "list_run_actions",
    "list_run_resources",
    "stream_run_events",
    "get_run_input",
    "list_run_inputs",
    "steer_project_run",
    "cancel_project_run",
    "get_command_receipt",
    "get_project_agent",
)
SUPPORT_PERMISSIONS = {
    "chat.use",
    "task.start",
    "case.read",
    "case.contribute",
    "task.cancel",
    "project.view",
}
EXECUTION_OPERATIONS = {"create_project_run", "submit_run_input", "steer_project_run"}
ORIGIN_PERMISSIONS = {
    "investigate": {"chat.use", "case.contribute", "task.start"},
    "message": {"chat.use", "case.contribute", "task.start"},
    "steer": {"chat.use", "case.contribute", "task.start"},
    "cancel": {"task.cancel"},
}


def selection_digest(value):
    """Synthetic fixture canonical JSON; selected strings/numbers are bounded ASCII/integer."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def asa_admission_errors(state):
    """Join stored observations, without implementing certificate/signature verification.

    current_selection_digest comes from current authenticated configuration;
    signed_selection_digest authenticates the pinned selection. Current human
    lease/permissions and Case/source access describe the actual caller. Receipt
    origin fields come from immutable Command, never caller request fields.
    """
    errors = set()
    request, invocation = state["request"], state["invocation"]
    if state["caller"] == "browser":
        if state["listener"] != "public-session" or not all(
            state[k] for k in ("session_current", "origin_valid", "csrf_valid")
        ):
            errors.add("ASA_BROWSER_AUTH")
        if request["entry_point"] != "project_run" or request["support_case"] is not None:
            errors.add("ASA_ORIGIN")
        if not {"project.runs.create", "project.models.use", "project.agents.read"} <= set(
            state["human_permissions"]
        ):
            errors.add("ASA_HUMAN_AUTHORITY")
        return sorted(errors)
    if state["caller"] != "asa-service":
        return ["ASA_CALLER"]
    registration, selection = state["registration"], state["selection"]
    operation = state["operation"]
    now = datetime.fromisoformat(state["now"])
    if (
        state["listener"] != "private-cert-required"
        or not state["peer_ca_verified"]
        or state["peer_certificate_sha256"] != registration["certificate_sha256"]
        or state["identity_header_present"]
        or state["synthetic_session_present"]
        or registration["service_role"] != "asa-service"
        or registration["audience"] != "aep"
    ):
        errors.add("ASA_SERVICE_IDENTITY")
    created, expires = (
        datetime.fromisoformat(registration[k]) for k in ("created_at", "expires_at")
    )
    if (
        not datetime.fromisoformat(state["certificate_not_before"]) <= created <= now < expires
        or expires
        > min(
            datetime.fromisoformat(state[k]) for k in ("certificate_not_after", "policy_expires_at")
        )
        or expires > datetime.fromisoformat(selection["expires_at"])
        or not 0 < (expires - created).total_seconds() <= 86400
        or registration["revoked_at"] is not None
        or registration["revision"] != state["current_registration_revision"]
    ):
        errors.add("ASA_REGISTRATION_CURRENT")
    scope = state["scope"]
    if any(registration[k] != scope[k] for k in ("tenant_id", "environment_id", "deployment_id")):
        errors.add("ASA_SCOPE")
    bindings = registration["project_bindings"]
    projects = [r["application_project_id"] for r in bindings]
    selected = [
        r for r in bindings if r["application_project_id"] == scope["application_project_id"]
    ]
    if len(projects) != len(set(projects)) or len(selected) != 1 or not 1 <= len(bindings) <= 100:
        errors.add("ASA_PROJECT_GRANT")
    if (
        state["operation"] not in ASA_OPERATIONS
        or len(selected) != 1
        or state["operation"] not in selected[0]["allowed_operations"]
    ):
        errors.add("ASA_OPERATION")
    digest = selection_digest(selection)
    if (
        len(selected) != 1
        or selected[0]["execution_selection_digest"] != digest
        or state["signed_selection_digest"] != digest
        or operation in {"create_project_run", "get_project_agent"}
        and state["current_selection_digest"] != digest
        or any(selection[k] != scope[k] for k in scope)
        or not now < datetime.fromisoformat(selection["expires_at"])
    ):
        errors.add("ASA_SELECTION")
    if request["entry_point"] != "support_agent" or not request["support_case"]:
        errors.add("ASA_ORIGIN")
    else:
        ref = request["support_case"]
        if (
            ref["admission_command_id"] != invocation["command_id"]
            or ref["case_id"] != invocation["case_id"]
            or ref["case_generation"] != invocation["generation"]
            or invocation["kind"] != "investigate"
            or operation in EXECUTION_OPERATIONS
            and (
                invocation["generation"] != state["current_case_generation"]
                or invocation["command_id"] != state["slot_command_id"]
            )
            or invocation["tenant_id"] != scope["tenant_id"]
            or invocation["application_project_id"] != scope["application_project_id"]
            or invocation["asa_service_registration_id"] != registration["registration_id"]
        ):
            errors.add("ASA_INVOCATION")
    if (
        not state["current_human_principal"]
        or not now < datetime.fromisoformat(state["current_human_lease_expires_at"])
        or not state["case_access"]
        or not state["source_access"]
    ):
        errors.add("ASA_HUMAN_AUTHORITY")
    permissions = set(state["human_permissions"])
    if operation in EXECUTION_OPERATIONS:
        if (
            not invocation["principal_id"]
            or invocation["principal_id"] != state["current_human_principal"]
            or not now < datetime.fromisoformat(invocation["identity_lease_expires_at"])
            or not ORIGIN_PERMISSIONS["investigate"] <= permissions
            or invocation["source_grant_revision"] != state["current_source_grant_revision"]
            or invocation["authorization_revision"] != state["current_human_authorization_revision"]
        ):
            errors.add("ASA_HUMAN_AUTHORITY")
    elif operation == "get_command_receipt":
        origin = state["receipt_origin_kind"]
        if (
            origin not in ORIGIN_PERMISSIONS
            or state["receipt_origin_principal_id"] != state["current_human_principal"]
            or state["receipt_origin_registration_id"] != registration["registration_id"]
            or not ORIGIN_PERMISSIONS.get(origin, set()) <= permissions
        ):
            errors.add("ASA_HUMAN_AUTHORITY")
    elif operation == "cancel_project_run":
        if "task.cancel" not in permissions:
            errors.add("ASA_HUMAN_AUTHORITY")
    elif operation in ASA_OPERATIONS and "case.read" not in permissions:
        errors.add("ASA_HUMAN_AUTHORITY")
    if operation in EXECUTION_OPERATIONS and (
        state["canceled"]
        or state["slot_state"] not in {"pending", "bound", "reconciliation_required"}
    ):
        errors.add("ASA_INVOCATION_FENCE")
    if state["operation"] == "create_project_run":
        if any(
            request[k] != selection[k]
            for k in (
                "agent_definition_id",
                "agent_revision",
                "model_bindings",
                "budget_profile_id",
            )
        ):
            errors.add("ASA_SELECTION_REQUEST")
        budget = state["case_budget"]
        if budget["spent"] + budget["held"] + state["requested_budget"] > budget["limit"]:
            errors.add("ASA_BUDGET")
        if (
            state["transport_command_id"] != invocation["command_id"]
            or state["new_run_count"] > 1
            or state["existing_run_id"] is not None
            and (
                state["new_run_count"] != 0 or state["response_run_id"] != state["existing_run_id"]
            )
        ):
            errors.add("ASA_SEMANTIC_DUPLICATE")
    elif state["operation"] == "get_project_agent":
        approved_agents = {
            (selection["agent_definition_id"], selection["agent_revision"]),
            *(
                (row["agent_definition_id"], row["agent_revision"])
                for row in selection["model_bindings"]
            ),
        }
        if (state["target_agent_id"], state["target_agent_revision"]) not in approved_agents:
            errors.add("ASA_AGENT_SCOPE")
    elif state["target_run_command_id"] != invocation["command_id"]:
        errors.add("ASA_FOREIGN_RUN")
    if state["operation"] in {"submit_run_input", "steer_project_run", "cancel_project_run"} and (
        state["control_command_registration_id"] != registration["registration_id"]
        or state["audit_registration_id"] != registration["registration_id"]
    ):
        errors.add("ASA_CALLER_AUDIT")
    return sorted(errors)


def ticket_errors(state):
    """Check ticket-only effects and conditional authority over frozen synthetic observations."""
    errors = set()
    kind, before, after = state["kind"], state["before"], state["after"]
    required = {"chat.use"} if kind == "create" else {"case.contribute"}
    if kind == "message":
        required.add("chat.use")
    if kind == "cancel":
        required = {"task.cancel"}
    if not required <= set(state["permissions"]) or not state["source_access"]:
        errors.add("ASA_TICKET_AUTHORITY")
    if (
        kind == "steer"
        and (before["run_id"] is not None or before["investigation_command_id"] is not None)
        and not {"chat.use", "task.start"} <= set(state["permissions"])
    ):
        errors.add("ASA_EXECUTION_AUTHORITY")
    if kind == "resume_authorization" and before["run_id"] is None:
        errors.add("ASA_NO_ADMITTED_WORK")
    if (kind in {"create", "message", "reopen"} or before["run_id"] is None) and (
        state["new_run_ids"]
        or state["execution_reservations"]
        or state["new_agent_ids"]
        or state["new_investigation_commands"]
    ):
        errors.add("ASA_TICKET_EXECUTION")
    if kind in {"create", "reopen"} and after["run_id"] is not None:
        errors.add("ASA_TICKET_RUN")
    if kind == "message" and after["objective_revision"] != before["objective_revision"]:
        errors.add("ASA_MESSAGE_OBJECTIVE")
    if kind == "reopen" and after["case_budget"] != before["case_budget"]:
        errors.add("ASA_BUDGET_REFILL")
    if kind == "steer" and state["expected_objective_revision"] != before["objective_revision"]:
        errors.add("ASA_OBJECTIVE_CAS")
    if state["receipt_status"] != 202 or state["command_run_id"] != after["run_id"]:
        errors.add("ASA_TICKET_RECEIPT")
    return sorted(errors)


def validate_asa_aep(load, domain, check):
    fixtures = load("fixtures/platform.json")
    for name, predicate in (
        ("asa_boundary", asa_admission_errors),
        ("ticket_boundary", ticket_errors),
    ):
        group = fixtures[name]
        for case in group["cases"]:
            state = deepcopy(group["base"])
            for mutation in case["mutations"]:
                parent = state
                for part in mutation["path"][:-1]:
                    parent = parent[part]
                parent[mutation["path"][-1]] = deepcopy(mutation["value"])
            issues = predicate(state)
            check(issues == case["expected_codes"], f"ASA boundary {case['name']}: {issues}")
    api = load("openapi.json")
    boundary = api["x-asa-service-boundary"]
    check(
        tuple(boundary["allowed_operations"]) == ASA_OPERATIONS, "ASA exact service route allowlist"
    )
    check(
        boundary["client_certificates"] == "required" and boundary["definition_authoring"] is False,
        "ASA private mTLS and no authoring",
    )
    operations = {
        op["operationId"]: op
        for methods in api["paths"].values()
        for op in methods.values()
        if isinstance(op, dict) and "operationId" in op
    }
    for name, op in operations.items():
        if name in ASA_OPERATIONS:
            mode = (
                "execution"
                if name in EXECUTION_OPERATIONS
                else "receipt"
                if name == "get_command_receipt"
                else "cancel"
                if name == "cancel_project_run"
                else "current-selection"
                if name == "get_project_agent"
                else "read"
            )
            check(
                op["x-asa-service-authority-mode"] == mode,
                "ASA operation-specific authority " + name,
            )
            check(
                op["security"] == [{"session": []}, {"workload": []}]
                and op["x-allowed-callers"] == ["browser", "asa-service"],
                "ASA exact caller boundary " + name,
            )
            check(
                [s["url"] for s in op["servers"]]
                == ["https://aep.example.com", "https://deployment-control.example.com"],
                "ASA separate listeners " + name,
            )
            for p in op.get("parameters", []):
                if p.get("name") == "X-CSRF-Token":
                    check(
                        p["required"] is False and p.get("x-required-for-callers") == ["browser"],
                        "ASA conditional browser CSRF " + name,
                    )
        else:
            check(
                "asa-service" not in op.get("x-allowed-callers", []),
                "ASA ungranted operation " + name,
            )
    check(
        "201" in operations["create_project_run"]["responses"]
        and "202" not in operations["create_project_run"]["responses"],
        "AEP Run remains 201 queued",
    )
    for name in ("create_case", "messages_case", "reopen_case"):
        check(
            "202" in operations[name]["responses"]
            and "task.start" not in operations[name]["x-access-permissions"],
            "ASA persistence has no execution admission " + name,
        )
    check(
        operations["steer_case"]["x-access-permissions"] == ["case.contribute"]
        and operations["steer_case"]["x-conditional-access"]["permissions"]
        == ["chat.use", "task.start"],
        "ASA conditional steer authority",
    )
    access = load("human-access.json")
    user = next(row for row in access["builtin_roles"] if row["role_id"] == "user")
    check(set(user["permissions"]) == SUPPORT_PERMISSIONS, "ASA User role support-only")
    check(
        set(domain["$defs"]["CaseCreate"]["properties"])
        == {"message", "application_project_id", "source_binding_id"},
        "ASA ticket input has no agent selection",
    )
