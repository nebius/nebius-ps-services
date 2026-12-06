"""AEP design predicates over synthetic fixtures; not application or cluster proof."""

from copy import deepcopy

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator
from .asa_aep_validation import validate_asa_aep


def budget_profile_errors(profiles):
    """Check catalog-wide predicates after strict profile shape validation."""
    errors = set()
    identifiers = [p["profile_id"] for p in profiles]
    if len(set(identifiers)) != len(identifiers):
        errors.add("AEP_BUDGET_PROFILE")
    if any(p["max_parallel_children"] > p["max_children"] for p in profiles):
        errors.add("AEP_BUDGET_ORDER")
    return errors


def profile_binding_errors(state, templates):
    """Resolve deployment-owned profiles; no inferred defaults or authority."""
    errors = set()
    settings = state["settings"]
    template = next(
        (item for item in templates["templates"] if item["template_id"] == settings["template_id"]),
        None,
    )
    if template is None:
        errors.add("AEP_TEMPLATE")
    elif settings["output_contract_id"] != template["output_contract_id"]:
        errors.add("AEP_OUTPUT_CONTRACT")
    if settings["runtime_profile_id"] != templates["runtime_profile_id"]:
        errors.add("AEP_RUNTIME_PROFILE")
    resources = [
        p for p in state["resource_profiles"] if p["profile_id"] == settings["resource_profile_id"]
    ]
    if len(resources) != 1 or resources[0]["workload_class"] != "runtime":
        errors.add("AEP_RESOURCE_PROFILE")
    budgets = [
        p for p in state["budget_profiles"] if p["profile_id"] == settings["budget_profile_id"]
    ]
    if len(budgets) != 1:
        errors.add("AEP_BUDGET_PROFILE")
    errors.update(budget_profile_errors(state["budget_profiles"]))
    return sorted(errors)


def agent_model_purpose(agent):
    """Map a trusted stored template/profile, never the caller's binding label."""
    template_purposes = {
        "support-agent": "investigation",
        "decision-advisor": "decision",
        "troubleshooter": "troubleshooting",
        "judge": "judging",
    }
    if agent["template"] in template_purposes:
        return template_purposes[agent["template"]]
    return {"coding": "code", "research": "investigation"}.get(agent.get("profile_id"), "general")


def binding_admission_errors(state):
    """Resolve explicit precedence and check current authority without fallback."""
    errors = set()
    required = (
        {"chat.use", "case.contribute", "task.start"}
        if state["caller_kind"] == "asa-service"
        else {"project.runs.create", "project.models.use", "project.agents.read"}
    )
    if not required <= set(state["permissions"]):
        errors.add("AEP_PERMISSION")
    scope = (state["tenant"], state["project"], state["environment"])
    agent = state["role_agent"]
    if state["run_budget_profile_id"] != state["agent"]["budget_profile_id"]:
        errors.add("AEP_BUDGET_MISMATCH")
    if (agent["tenant"], agent["project"], agent["environment"]) != scope:
        errors.add("AEP_AGENT_SCOPE")
    if agent["state"] != "active" or not state["project_active"]:
        errors.add("AEP_INACTIVE")
    choices = [
        ("run", state["binding"]["selection"]),
        ("agent", agent["model_selection"]),
        ("project", state["project_defaults"].get(state["binding"]["purpose"])),
        ("parent", state["parent_selection"]),
    ]
    selected, source = next(
        ((value, source) for source, value in choices if value is not None), (None, None)
    )
    config = state["configurations"].get(selected)
    if config is None:
        return sorted(errors | {"AEP_SELECTION_MISSING"}), source, selected
    if (config["tenant"], config["project"], config["environment"]) != scope:
        errors.add("AEP_MODEL_SCOPE")
    if config["state"] != "active" or not config["qualified"]:
        errors.add("AEP_MODEL_UNQUALIFIED")
    if config["availability"] != "available":
        errors.add("AEP_MODEL_UNAVAILABLE")
    if (
        not config["policy_allowed"]
        or config["purpose"] in {"embedding", "memory"}
        or state["binding"]["role"] not in config["supported_roles"]
    ):
        errors.add("AEP_MODEL_POLICY")
    connection = state["connections"].get(config["connection_id"])
    if connection is None:
        return sorted(errors | {"AEP_CONNECTION_MISSING"}), source, selected
    if connection["tenant"] != scope[0] or connection["environment"] != scope[2]:
        errors.add("AEP_CONNECTION_SCOPE")
    if connection["state"] != "active":
        errors.add("AEP_CONNECTION_INACTIVE")
    grant = state["grants"].get(config["grant_id"])
    if connection["owner_scope"] == "tenant":
        if (
            not grant
            or grant["state"] != "active"
            or (grant["tenant"], grant["project"], grant["environment"]) != scope
            or grant["connection_id"] != config["connection_id"]
            or config["profile"] not in grant["allowed_profiles"]
        ):
            errors.add("AEP_GRANT_DENIED")
    elif connection["project"] != scope[1] or config["grant_id"] is not None:
        errors.add("AEP_CONNECTION_SCOPE")
    # Every live budget reservation includes unsettled/uncertain usage.
    if not {"project", "tenant", "provider", "run"} <= state["budgets"].keys():
        errors.add("AEP_BUDGET")
    for budget in state["budgets"].values():
        if budget["spent"] + budget["held"] + state["requested"] > budget["limit"]:
            errors.add("AEP_BUDGET")
    if state["entry_point"] == "project_run" and state["support_case"] is not None:
        errors.add("AEP_SUPPORT_LINK")
    if (state["caller_kind"] == "browser") != (state["entry_point"] == "project_run"):
        errors.add("AEP_CALLER_ORIGIN")
    if state["entry_point"] == "support_agent":
        case = state["support_case"]
        if (
            not case
            or (case["tenant"], case["project"]) != scope[:2]
            or not case["current_generation"]
            or case["admission_command_id"] != state["admission_command_id"]
            or state["agent"]["template"] != "support-agent"
            or not {"case.contribute", "chat.use", "task.start"} <= set(state["permissions"])
        ):
            errors.add("AEP_SUPPORT_LINK")
    required_extensions = set(state["mandatory_extensions"]) | set(agent["extensions"])
    for ref in required_extensions:
        ext = state["extensions"].get(ref)
        if not ext or ext["state"] != "active" or not ext["validated"]:
            errors.add("AEP_EXTENSION_BLOCKED")
        elif ext["executable"] and ext["execution_owner"] == "C-21":
            errors.add("AEP_EXECUTABLE_ISOLATION")
    if not set(agent["extensions"]) <= set(state["effective_extensions"]):
        errors.add("AEP_EXTENSION_BINDING")
    if not set(state["mandatory_extensions"]) <= set(state["effective_extensions"]):
        errors.add("AEP_MANDATORY_EXTENSION")
    return sorted(errors), source, selected


def admission_errors(state):
    """Resolve every admitted role; an invalid explicit choice cannot fall back."""
    errors, resolved, pending = set(), {}, list(state["model_bindings"])
    ids = [row["slot_id"] for row in pending]
    roles = [row["role"] for row in pending]
    if (
        len(ids) != len(set(ids))
        or len(pending) > 9
        or any(roles.count(role) != 1 for role in ["root", "reviewer", "verifier"])
    ):
        return ["AEP_BINDING_SET"], {}
    if any((row["role"] == "root") != (row["parent_slot_id"] is None) for row in pending):
        return ["AEP_BINDING_GRAPH"], {}
    for row in pending:
        identity = {
            "agent_definition_id": row["agent_definition_id"],
            "agent_revision": row["agent_revision"],
        }
        expected = (
            {
                "agent_definition_id": state["agent"]["agent_definition_id"],
                "agent_revision": state["agent"]["revision"],
            }
            if row["role"] == "root"
            else state["assigned_helpers"].get(row["slot_id"])
            if row["role"] == "helper"
            else state["mandatory_agents"].get(row["role"])
        )
        if identity != expected:
            errors.add("AEP_BINDING_AUTHORITY")
        if (
            row["role"] in {"reviewer", "verifier"}
            and row["selection"] is not None
            and not state["mandatory_overrides_allowed"]
        ):
            errors.add("AEP_DUTY_MODEL_AUTHORITY")
    while pending:
        ready = [
            row
            for row in pending
            if row["parent_slot_id"] is None or row["parent_slot_id"] in resolved
        ]
        if not ready:
            errors.add("AEP_BINDING_CYCLE")
            break
        for binding in ready:
            role_agent = (
                state["agent"]
                if binding["agent_definition_id"] == state["agent"]["agent_definition_id"]
                else state["agents"].get(binding["agent_definition_id"])
            )
            if (
                not role_agent
                or role_agent["revision"] != binding["agent_revision"]
                or binding["role"] not in role_agent["allowed_roles"]
            ):
                errors.add("AEP_BINDING_AGENT")
                resolved[binding["slot_id"]] = {"source": None, "selection": None}
                pending.remove(binding)
                continue
            purpose = {"reviewer": "review", "verifier": "verification"}.get(
                binding["role"], agent_model_purpose(role_agent)
            )
            if binding["purpose"] != purpose:
                errors.add("AEP_BINDING_PURPOSE")
                resolved[binding["slot_id"]] = {"source": None, "selection": None}
                pending.remove(binding)
                continue
            local = {
                **state,
                "role_agent": role_agent,
                "binding": binding,
                "parent_selection": resolved.get(binding["parent_slot_id"], {}).get("selection"),
            }
            codes, source, selected = binding_admission_errors(local)
            errors.update(codes)
            resolved[binding["slot_id"]] = {"source": source, "selection": selected}
            pending.remove(binding)
    return sorted(errors), resolved


def runtime_errors(state):
    """Check binding/recovery observations supplied by fixtures, never observe Pods."""
    errors = set()
    bindings = state["bindings"]
    pod_owners = {}
    roots = set()
    for binding in bindings:
        owner = (
            binding["tenant"],
            binding["project"],
            binding["run"],
            binding["epoch"],
            binding["task"],
            binding["role"],
        )
        if binding["pod"] in pod_owners and pod_owners[binding["pod"]] != owner:
            errors.add("AEP_POD_SHARED")
        pod_owners[binding["pod"]] = owner
        if binding["state"] != "released" and binding["role"] == "root":
            key = (binding["tenant"], binding["project"], binding["run"], binding["epoch"])
            if key in roots:
                errors.add("AEP_DUPLICATE_ROOT")
            roots.add(key)
        if binding["provider_key_present"]:
            errors.add("AEP_SECRET_DISCLOSURE")
        if binding["executable_upload_present"]:
            errors.add("AEP_EXECUTABLE_ISOLATION")
    duties = [b for b in bindings if b["role"] in {"root", "reviewer", "verifier"}]
    writable = [b["workspace"] for b in duties if b["workspace"] is not None]
    if len(writable) != len(set(writable)):
        errors.add("AEP_REVIEW_WORKSPACE_SHARED")
    recovery = state["recovery"]
    if recovery["release_requested"] and not all(
        recovery[k]
        for k in ["checkpoint_committed", "old_epoch_fenced", "quiescent", "cleanup_confirmed"]
    ):
        errors.add("AEP_RELEASE_UNSAFE")
    if recovery["resume_requested"] and not all(
        recovery[k]
        for k in [
            "checkpoint_committed",
            "old_epoch_fenced",
            "quiescent",
            "effects_reconciled",
            "current_authority",
            "new_epoch_reserved",
        ]
    ):
        errors.add("AEP_RESUME_UNSAFE")
    if recovery["retry_effect"] and not recovery["effects_reconciled"]:
        errors.add("AEP_EFFECT_UNCERTAIN")
    if recovery["model_changed"]:
        errors.add("AEP_MODEL_PIN")
    return sorted(errors)


def validate_platform(load, domain, check):
    fixtures = load("fixtures/platform.json")
    validate_asa_aep(load, domain, check)
    for fixture in load("fixtures/domain.json")["fixtures"]:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            issues = budget_profile_errors(fixture["value"]["spec"]["agent_budget_profiles"])
            check(not issues, f"Deployment budget profiles {fixture['name']}: {sorted(issues)}")
    for case in fixtures["profile_binding_cases"]:
        state = deepcopy(fixtures["profile_binding_base"])
        for mutation in case["mutations"]:
            parent = state
            for part in mutation["path"][:-1]:
                parent = parent[part]
            parent[mutation["path"][-1]] = deepcopy(mutation["value"])
        issues = profile_binding_errors(state, load("agent-templates.json"))
        check(issues == case["errors"], f"Agent profile binding {case['name']}: {issues}")

    for family, evaluate in [("admission", admission_errors), ("runtime", runtime_errors)]:
        group = fixtures[family]
        names = [case["name"] for case in group["cases"]]
        check(len(names) == len(set(names)), "AEP duplicate fixture names")
        for case in group["cases"]:
            state = deepcopy(group["base"])
            for mutation in case["mutations"]:
                parent = state
                for part in mutation["path"][:-1]:
                    parent = parent[part]
                parent[mutation["path"][-1]] = deepcopy(mutation["value"])
            result = evaluate(state)
            codes = result[0] if family == "admission" else result
            check(codes == sorted(case["expected_codes"]), f"AEP {family} {case['name']}: {codes}")
            if family == "admission":
                check(result[1] == case["bindings"], f"AEP selection {case['name']}")
    for fixture in fixtures["schemas"]:
        validator = Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + fixture["definition"]},
            format_checker=FormatChecker(),
        )
        check(
            validator.is_valid(fixture["value"]) == fixture["valid"],
            "AEP schema " + fixture["name"],
        )
    templates = load("agent-templates.json")["templates"]
    by_id = {row["template_id"]: row for row in templates}
    check(
        set(by_id)
        == {"managed-agent", "support-agent", "decision-advisor", "troubleshooter", "judge"},
        "AEP template catalog",
    )
    check(
        by_id["managed-agent"]["required_support_bundle"] is None,
        "AEP general template must not require support bundle",
    )
    check(
        by_id["support-agent"]["required_support_bundle"] == "support-agent-skills/catalog.json",
        "AEP support template bundle owner",
    )
    operations = {
        op["operationId"]: op
        for methods in load("openapi.json")["paths"].values()
        for op in methods.values()
        if isinstance(op, dict) and "operationId" in op
    }
    for name in [
        "create_project_agent",
        "create_project_run",
        "get_run_execution_snapshot",
        "resume_project_run_authorization",
    ]:
        check(name in operations, "AEP API " + name)
