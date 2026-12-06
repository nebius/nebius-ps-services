"""Static authoring contract oracles over synthetic inputs; no product execution."""

import hashlib
from copy import deepcopy

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator
from .sdk_runtime_validation import canonical_json


def authoring_errors(state):
    """Check intersections and immutable evidence, independent of UI suggestions."""
    errors = set()
    if state["phase"] in {"save", "check", "activate"} and state["work_started"]:
        errors.add("AUTHORING_SIDE_EFFECT")
    if not state["same_project"] or not state["current_authority"]:
        errors.add("AUTHORING_SCOPE")
    requested, effective, ceiling = (state[k] for k in ["requested", "effective", "ceiling"])
    ordered = {
        "workspace_files": ["none", "read_selected", "write_selected"],
        "external_effects": ["none", "propose", "authorized"],
        "public_web": ["off", "governed"],
        "code_execution": ["off", "isolated"],
        "code_egress": ["none", "allowlisted"],
        "memory": ["off", "project_scoped"],
    }
    for key, values in ordered.items():
        if values.index(effective[key]) > min(
            values.index(requested[key]), values.index(ceiling[key])
        ):
            errors.add("SAFEGUARD_EXPANSION")
    for key in ["private_connection_ids", "code_destination_ids"]:
        if not set(effective[key]) <= set(requested[key]) & set(ceiling[key]):
            errors.add("SAFEGUARD_EXPANSION")
    for key in ["optional_helpers", "background_eligible"]:
        if effective[key] and not (requested[key] and ceiling[key]):
            errors.add("SAFEGUARD_EXPANSION")
    for key in [
        "max_helpers",
        "max_parallel_helpers",
        "max_depth",
        "max_model_calls",
        "max_cost_microunits",
        "max_duration_seconds",
    ]:
        if effective[key] > min(requested[key], ceiling[key]):
            errors.add("SAFEGUARD_EXPANSION")
    if effective["max_parallel_helpers"] > effective["max_helpers"]:
        errors.add("HELPER_LIMIT")
    if state["used_public_web"] and effective["public_web"] == "off":
        errors.add("WEB_DENIED")
    if not set(state["used_private_connections"]) <= set(effective["private_connection_ids"]):
        errors.add("PRIVATE_CONNECTION_DENIED")
    if not set(state["used_code_destinations"]) <= set(effective["code_destination_ids"]):
        errors.add("CODE_EGRESS_DENIED")
    if state["code_executed"] and (
        effective["code_execution"] != "isolated" or not state["qualified_isolation"]
    ):
        errors.add("CODE_ISOLATION")
    selected = (
        set(state["agent_roots"]) & set(state["workspace_roots"]) & set(state["attachment_roots"])
    )
    if set(state["effective_optional_roots"]) != selected:
        errors.add("TOOL_INTERSECTION")
    if not state["mandatory_present"]:
        errors.add("MANDATORY_DUTY")
    if not state["dependency_closure_ready"]:
        errors.add("TOOL_DEPENDENCY")
    for tool in state["tools"]:
        if (
            tool["state"] != "ready"
            or not tool["same_project"]
            or tool["admitted_revision"] != tool["selected_revision"]
        ):
            errors.add("TOOL_UNAVAILABLE")
        if not set(tool["operations"]) <= set(tool["allowed_operations"]):
            errors.add("TOOL_OPERATION_DENIED")
        if not tool["connection_authorized"]:
            errors.add("TOOL_CONNECTION_DENIED")
    if state["auto_imported_task_file"]:
        errors.add("TOOL_IMPLICIT_INSTALL")
    if state["install_succeeded_attach_failed"] and state["uninstalled_shared_tool"]:
        errors.add("TOOL_COMPENSATION")
    if state["setup_draft_revision"] != state["current_draft_revision"]:
        errors.add("AUTHORING_REVISION_CONFLICT")
    if state["copied_private_content"] or state["copied_credentials"]:
        errors.add("DUPLICATION_DISCLOSURE")
    helpers = state["helpers"]
    if helpers and not effective["optional_helpers"]:
        errors.add("HELPERS_DISABLED")
    if len(helpers) > effective["max_helpers"]:
        errors.add("HELPER_LIMIT")
    if any(h["depth"] > effective["max_depth"] or h["cycle"] for h in helpers):
        errors.add("HELPER_GRAPH")
    if any(not h["narrowed"] or not h["exact_revision"] for h in helpers):
        errors.add("HELPER_AUTHORITY")
    for field in ["calls", "cost"]:
        limit = effective["max_model_calls" if field == "calls" else "max_cost_microunits"]
        if (
            state["root_reserved"][field]
            + state["mandatory_reserved"][field]
            + sum(h[field] for h in helpers)
            > limit
        ):
            errors.add("AGGREGATE_BUDGET")
    if state["test"] and state["external_write"] and not state["exact_effect_authorization"]:
        errors.add("TEST_EFFECT_DENIED")
    if state["background"] and not all(
        state[k] for k in ["grant_current", "grant_scoped", "grant_finite", "identity_current"]
    ):
        errors.add("BACKGROUND_AUTHORIZATION")
    if state["background"] and not effective["background_eligible"]:
        errors.add("BACKGROUND_DISABLED")
    if state["implementation_work"] and not state["accepted_specification"]:
        errors.add("SPECIFICATION_REQUIRED")
    if not all(
        state[k]
        for k in [
            "upload_digest_matches",
            "upload_size_matches",
            "upload_unexpired",
            "upload_same_workspace",
        ]
    ):
        errors.add("UPLOAD_ADMISSION")
    if not state["intent_matches"] or not state["start_revision_matches"]:
        errors.add("START_INTENT_CONFLICT")
    if (
        not state["agent_read_at_admit"]
        or (state["start_new_workspace"] and not state["workspace_create_permission"])
        or (not state["start_new_workspace"] and not state["workspace_edit_permission"])
    ):
        errors.add("START_PERMISSION")
    if state["admitted_run_count"] > 1:
        errors.add("START_DUPLICATE_RUN")
    if not state["uploads_ready"] or not state["input_manifest_matches"]:
        errors.add("INPUT_NOT_READY")
    if state["resume"] and (not state["prior_epoch_quiescent"] or not state["denials_current"]):
        errors.add("RESUME_DENIED")
    for binding in state["model_bindings"]:
        if not binding["qualified"] or not binding["current_grant"]:
            errors.add("MODEL_UNAVAILABLE")
        if not binding["settings_supported"] or not binding["capability_digest_matches"]:
            errors.add("MODEL_SETTINGS")
        stages = binding["propagated_stages"]
        required = {"launch", "request", "prepared", "dispatch", "checkpoint", "result", "usage"}
        if set(stages) != required or any(
            value
            != {"binding_id": binding["admitted_id"], "binding_digest": binding["admitted_digest"]}
            for value in stages.values()
        ):
            errors.add("MODEL_BINDING_PIN")
    return sorted(errors)


def model_settings_errors(choice, supported):
    """Reject stale, unknown or out-of-range choices rather than ignoring them."""
    requested = choice["settings"]
    if all(value is None for value in requested.values()):
        return []
    if supported["state"] != "qualified":
        return ["MODEL_SETTINGS_UNQUALIFIED"]
    if choice["settings_capability_digest"] != supported["settings_digest"]:
        return ["MODEL_SETTINGS_STALE"]
    errors = set()
    effort = requested["reasoning_effort"]
    if effort is not None and effort not in supported["reasoning_effort_values"]:
        errors.add("MODEL_EFFORT_UNSUPPORTED")
    temperature = requested["temperature"]
    bounds = supported["temperature_range"]
    if temperature is not None and (
        bounds is None or not bounds["minimum"] <= temperature <= bounds["maximum"]
    ):
        errors.add("MODEL_TEMPERATURE_UNSUPPORTED")
    output = requested["max_output_tokens"]
    if output is not None and not 1 <= output <= supported["max_output_tokens"]:
        errors.add("MODEL_OUTPUT_LIMIT")
    return sorted(errors)


def component_intersection(layers):
    """Optional components narrow at every selection layer; no implicit union."""
    indexes = [{(r["installation_id"], r["component_id"]): r for r in layer} for layer in layers]
    if any(len(index) != len(layer) for index, layer in zip(indexes, layers, strict=False)):
        raise ValueError("TOOL_COMPONENT_DUPLICATE")
    keys = set(indexes[0]).intersection(*(set(index) for index in indexes[1:]))
    resolved = []
    for key in sorted(keys):
        rows = [index[key] for index in indexes]
        if any(row["connection_binding"] != rows[0]["connection_binding"] for row in rows):
            continue
        resolved.append(
            {
                "installation_id": key[0],
                "component_id": key[1],
                "operation_ids": sorted(
                    set(rows[0]["operation_ids"]).intersection(
                        *(set(row["operation_ids"]) for row in rows[1:])
                    )
                ),
                "target_scope_ids": sorted(
                    set(rows[0]["target_scope_ids"]).intersection(
                        *(set(row["target_scope_ids"]) for row in rows[1:])
                    )
                ),
                "connection_binding": rows[0]["connection_binding"],
            }
        )
    return resolved


def receipt_apply(receipts, tenant, principal, key, digest, operation, target):
    """Minimal specification of scope-aware exactly-once receipt lookup, not storage."""
    identity = (tenant, principal, operation, target, key)
    if identity in receipts:
        stored = receipts[identity]
        if stored["digest"] != digest:
            return "conflict", stored["id"]
        return "replay", stored["id"]
    receipt = {"digest": digest, "id": f"receipt-{len(receipts) + 1}"}
    receipts[identity] = receipt
    return "created", receipt["id"]


def prepare_helper_choices(bindings, helpers):
    """Prefill saved helper overrides before review; no new resolution tier."""
    result = deepcopy(bindings)
    slots = {h["slot_id"]: h for h in helpers}
    if len(slots) != len(helpers):
        raise ValueError("AEP_BINDING_SET")
    for row in result:
        if row["role"] != "helper":
            continue
        helper = slots.get(row["slot_id"])
        if not helper or any(
            row[k] != helper[k] for k in ["agent_definition_id", "agent_revision"]
        ):
            raise ValueError("AEP_BINDING_AUTHORITY")
        row["selection"] = deepcopy(helper["model_selection"])
    return result


def accept_specification(head, candidate, request, permissions):
    """Sequential CAS oracle; application transactions require separate proof."""
    if "project.specifications.accept" not in permissions:
        return "forbidden", head
    if request["expected_accepted_head"] != head:
        return "conflict", head
    if (
        candidate["state"] != "ready"
        or candidate["revision"] != request["expected_revision"]
        or candidate["digest"] != request["digest"]
    ):
        return "candidate_conflict", head
    return "accepted", {k: candidate[k] for k in ["specification_id", "revision", "digest"]}


def save_tool_setup(stored, request, principal, project, agent, installation):
    """Model the scoped editor record CAS, without running an installer."""
    if stored and (
        stored["initiating_principal_id"] != principal
        or stored["application_project_id"] != project
    ):
        return "forbidden", stored
    if request["expected_setup_revision"] != (stored["setup_revision"] if stored else 0):
        return "conflict", stored
    context = request["context"]
    if (
        context["agent_definition_id"] != agent["agent_definition_id"]
        or context["expected_revision"] != agent["revision"]
        or context["candidate_digest"] != agent["candidate_digest"]
    ):
        return "draft_conflict", stored
    selected = context["installation"]
    if selected is not None and (
        not installation
        or installation["application_project_id"] != project
        or any(selected[k] != installation[k] for k in selected)
    ):
        return "installation_conflict", stored
    return "saved", {
        "application_project_id": project,
        "initiating_principal_id": principal,
        "setup_revision": request["expected_setup_revision"] + 1,
        "context": deepcopy(context),
    }


def save_tool_setup_command(
    store, request, scope, agent, installation, permissions, key, updated_at
):
    """One detached synthetic state transition; no database or HTTP execution."""
    stored = store["setup"]
    if (
        "project.agents.manage" not in permissions
        or request["context"]["installation"] is not None
        and "project.tools.read" not in permissions
        or any(
            agent[field] != scope[field]
            for field in ("tenant_id", "application_project_id", "agent_definition_id")
        )
        or stored is not None
        and (
            stored["tenant_id"] != scope["tenant_id"]
            or stored["application_project_id"] != scope["application_project_id"]
            or stored["initiating_principal_id"] != scope["principal_id"]
            or stored["context"]["agent_definition_id"] != scope["agent_definition_id"]
        )
    ):
        return "forbidden", None, store
    operation = "save_agent_tool_setup"
    target = {
        field: scope[field]
        for field in ("tenant_id", "application_project_id", "agent_definition_id")
    }
    identity = (
        scope["tenant_id"],
        scope["principal_id"],
        operation,
        scope["application_project_id"],
        scope["agent_definition_id"],
        key,
    )
    digest = hashlib.sha256(
        canonical_json(
            {
                "operation": operation,
                "target": target,
                "body": request,
            }
        ).encode()
    ).hexdigest()
    receipt = store["receipts"].get(identity)
    if receipt is not None:
        if receipt["digest"] != digest:
            return "conflict", None, store
        return "replay", deepcopy(receipt["result"]), store
    status, record = save_tool_setup(
        stored, request, scope["principal_id"], scope["application_project_id"], agent, installation
    )
    if status != "saved":
        return status, None, store
    record = {**record, "tenant_id": scope["tenant_id"], "updated_at": updated_at}
    updated = deepcopy(store)
    updated["setup"] = deepcopy(record)
    updated["receipts"][identity] = {"digest": digest, "result": deepcopy(record)}
    return "saved", record, updated


def workspace_binding_errors(objects, domain):
    """Join actual typed synthetic objects; no current-authority or runtime grant."""
    selection, agent, principal = (objects[key] for key in ("selection", "agent", "principal"))
    records = [("WorkspaceCapabilitySelection", selection), ("AgentDefinition", agent)]
    for bundle in objects["bindings"]:
        records.extend(
            (definition, bundle[key])
            for key, definition in (
                ("attachment", "WorkspaceAgentAttachment"),
                ("capability", "WorkspaceCapabilityBinding"),
                ("execution", "WorkspaceExecutionBinding"),
            )
        )
    if any(
        not Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition},
            format_checker=FormatChecker(),
        ).is_valid(record)
        for definition, record in records
    ):
        return ["WORKSPACE_BINDING_SCHEMA"]
    errors = set()
    scope = ("tenant_id", "application_project_id", "cloud_workspace_id")
    if any(agent[field] != selection[field] for field in scope[:2]) or any(
        principal[field] != selection[field] for field in scope
    ):
        errors.add("WORKSPACE_SCOPE")
    for bundle in objects["bindings"]:
        attachment, capability, execution = (
            bundle[key] for key in ("attachment", "capability", "execution")
        )
        if any(
            row[field] != selection[field]
            for row in (attachment, capability, execution)
            for field in scope
        ):
            errors.add("WORKSPACE_SCOPE")
        if (
            capability["selection_revision"] != selection["revision"]
            or capability["attachment_id"] != attachment["attachment_id"]
            or capability["attachment_revision"] != attachment["revision"]
            or any(
                row["agent_definition_id"] != agent["agent_definition_id"]
                or row["agent_revision"] != agent["revision"]
                for row in (attachment, capability)
            )
            or capability["principal_id"] != principal["principal_id"]
            or execution["capability_binding_id"] != capability["binding_id"]
            or execution["capability_binding_digest"] != capability["digest"]
        ):
            errors.add("WORKSPACE_BINDING_JOIN")
        if attachment["state"] != "active" or agent["state"] != "active":
            errors.add("WORKSPACE_BINDING_INACTIVE")
        roots = (
            set(selection["installation_ids"])
            & set(attachment["installation_ids"])
            & set(agent["settings"]["extension_installation_ids"])
        )
        try:
            components = component_intersection(
                [
                    selection["tool_selections"],
                    agent["settings"]["tool_selections"],
                    attachment["tool_selections"],
                ]
            )
        except ValueError:
            errors.add("WORKSPACE_TOOL_INTERSECTION")
            continue
        expected = {
            (row["installation_id"], row["component_id"]): row
            for row in components
            if row["installation_id"] in roots
        }
        selected = [
            row for row in capability["effective_capabilities"] if row["origin"] == "selected"
        ]
        actual = {(row["installation_id"], row["component_id"]): row for row in selected}
        if len(actual) != len(selected) or set(actual) != set(expected):
            errors.add("WORKSPACE_TOOL_INTERSECTION")
        for identity in set(actual) & set(expected):
            row, ceiling = actual[identity], expected[identity]
            connection = ceiling["connection_binding"]
            if (
                any(
                    set(row[field]) != set(ceiling[field])
                    for field in ("operation_ids", "target_scope_ids")
                )
                or row["connection_id"] != (connection["connection_id"] if connection else None)
                or connection is not None
                and row["configuration_revision"] != connection["configuration_revision"]
            ):
                errors.add("WORKSPACE_TOOL_INTERSECTION")
    return sorted(errors)


def validate_authoring(load, domain, check):
    fixtures = load("fixtures/agent-authoring.json")
    for row in fixtures["schemas"]:
        validator = Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + row["definition"]},
            format_checker=FormatChecker(),
        )
        issues = list(validator.iter_errors(row["value"]))
        check(
            (not issues) == row["valid"],
            f"Authoring schema {row['name']}: {[e.message for e in issues]}",
        )
    for case in fixtures["cases"]:
        state = deepcopy(fixtures["base"])
        for change in case["mutations"]:
            parent = state
            for part in change["path"][:-1]:
                parent = parent[part]
            parent[change["path"][-1]] = deepcopy(change["value"])
        errors = authoring_errors(state)
        check(errors == sorted(case["errors"]), f"Authoring {case['name']}: {errors}")
    for row in fixtures["settings_cases"]:
        check(
            model_settings_errors(row["choice"], row["supported"]) == row["errors"],
            "Model settings " + row["name"],
        )
    for row in fixtures["component_cases"]:
        try:
            resolved = component_intersection(row["layers"])
            errors = []
        except ValueError as error:
            resolved, errors = None, [str(error)]
        check(
            resolved == row.get("expected") and errors == row.get("errors", []),
            "Tool components " + row["name"],
        )
    receipts = {}
    for row in fixtures["receipt_cases"]:
        actual = receipt_apply(
            receipts,
            row["tenant"],
            row["principal"],
            row["key"],
            row["digest"],
            row["operation"],
            row["target"],
        )
        check(list(actual) == row["expected"], "Authoring receipt " + row["name"])
    for row in fixtures["helper_choice_cases"]:
        try:
            actual, errors = prepare_helper_choices(row["bindings"], row["helpers"]), []
        except ValueError as error:
            actual, errors = None, [str(error)]
        check(
            actual == row.get("expected") and errors == row.get("errors", []),
            "Saved helper choice " + row["name"],
        )
    for row in fixtures["specification_acceptance_cases"]:
        head = row["head"]
        for step in row["steps"]:
            result, head = accept_specification(
                head, step["candidate"], step["request"], step["permissions"]
            )
            check(
                result == step["expected"] and head == step["expected_head"],
                "Specification acceptance " + row["name"] + " " + step["name"],
            )
    for row in fixtures["tool_setup_cases"]:
        result, stored = save_tool_setup(
            row["stored"],
            row["request"],
            row["principal"],
            row["project"],
            row["agent"],
            row["installation"],
        )
        check(
            result == row["expected"] and stored == row["expected_record"],
            "Tool setup context " + row["name"],
        )
    for row in fixtures["tool_setup_receipt_cases"]:
        context = deepcopy(fixtures["tool_setup_receipt_cases"][0]["base"])
        store, results = {"setup": None, "receipts": {}}, {}
        for step in row["steps"]:
            for mutation in step["mutations"]:
                parent = context
                for part in mutation["path"][:-1]:
                    parent = parent[part]
                parent[mutation["path"][-1]] = deepcopy(mutation["value"])
            before = deepcopy(store)
            status, result, updated = save_tool_setup_command(store=store, **context)
            label = "Tool setup receipt " + row["name"] + " " + step["name"]
            check(store == before, label + " immutable inputs")
            check(status == step["expected"], label + " status")
            check(
                (updated["setup"]["setup_revision"] if updated["setup"] else 0)
                == step["expected_setup_revision"],
                label + " revision",
            )
            check(len(updated["receipts"]) == step["expected_receipts"], label + " receipt count")
            if status != "saved":
                check(updated == before, label + " no failed/replay mutation")
            if result is not None:
                check(
                    Draft202012Validator(
                        {"$defs": domain["$defs"], "$ref": "#/$defs/AgentToolSetupRecord"},
                        format_checker=FormatChecker(),
                    ).is_valid(result),
                    label + " record schema",
                )
            if step["same_result_as"] is not None:
                check(result == results[step["same_result_as"]], label + " original result")
            store, results[step["name"]] = updated, deepcopy(result)
    for row in fixtures["workspace_binding_cases"]:
        objects = deepcopy(fixtures["workspace_binding_cases"][0]["objects"])
        for mutation in row["mutations"]:
            parent = objects
            for part in mutation["path"][:-1]:
                parent = parent[part]
            parent[mutation["path"][-1]] = deepcopy(mutation["value"])
        before = deepcopy(objects)
        errors = workspace_binding_errors(objects, domain)
        check(errors == row["errors"], "Workspace binding " + row["name"] + " " + str(errors))
        check(objects == before, "Workspace binding " + row["name"] + " immutable definitions")
    profiles = load("agent-templates.json")["profiles"]
    check(
        {p["profile_id"] for p in profiles}
        == {
            "general",
            "coding",
            "research",
            "knowledge",
            "data-analyst",
            "support",
            "decision-advisor",
            "troubleshooter",
            "judge",
        },
        "Nine curated profiles",
    )
    validator = Draft202012Validator({"$defs": domain["$defs"], "$ref": "#/$defs/AgentProfile"})
    for profile in profiles:
        check(validator.is_valid(profile), "Curated profile " + profile["profile_id"])
    operations = {
        op["operationId"]: op
        for methods in load("openapi.json")["paths"].values()
        for op in methods.values()
    }
    check(
        operations["prepare_agent_start"]["x-conditional-access"]
        == {
            "new_workspace": ["project.workspaces.create"],
            "existing_workspace": [
                "project.workspaces.write",
                "project.workspaces.agents.configure",
            ],
        },
        "Start allocation/reuse permissions remain distinct",
    )
    check(
        operations["admit_agent_start"]["x-access-permissions"]
        == operations["create_project_run"]["x-access-permissions"],
        "Start final admission preserves canonical Run permissions",
    )
    for operation, permission in [
        ("list_workspace_specifications", "read"),
        ("create_specification_revision", "write"),
        ("accept_specification_revision", "accept"),
    ]:
        check(
            operations[operation]["x-access-permissions"]
            == ["project.specifications." + permission],
            "Separate specification permission " + operation,
        )
    for operation in ["get_agent_tool_setup", "save_agent_tool_setup"]:
        check(
            any(
                response.get("content", {})
                .get("application/json", {})
                .get("schema", {})
                .get("$ref", "")
                .endswith("/AgentToolSetupRecord")
                for response in operations[operation]["responses"].values()
            ),
            "Durable tool setup owner " + operation,
        )
    defs = domain["$defs"]
    check(
        "model_selection" not in defs["RunCreate"]["properties"]
        and "resolved_model" not in defs["RunExecutionSnapshot"]["properties"],
        "No legacy single-model Run dispatch path",
    )
    for name in [
        "TaskLaunch",
        "ModelRequest",
        "Checkpoint",
        "TaskResult",
        "PreparedModelInput",
        "ModelDispatchEvidence",
    ]:
        check("model_binding" in defs[name]["required"], "Model binding propagation " + name)
    check(
        "model_binding" not in defs["ServiceModelRequest"]["properties"],
        "Service inference is independent of Run role bindings",
    )
    check(
        set(defs["PrepareModelInputRequest"]["properties"])
        == {"expected_context_revision", "expected_progress_sequence"},
        "Model binding is resolved from trusted task admission",
    )
