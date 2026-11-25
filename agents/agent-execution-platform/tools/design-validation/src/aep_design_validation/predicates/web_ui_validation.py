"""Read-only Web UI contract checks, not product or authorization implementation."""

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def validate_web_ui(load, domain, check):
    """Check case-free projection wiring and strict positive/negative examples."""
    definitions = domain["$defs"]
    for fixture in load("fixtures/web-ui.json")["schemas"]:
        schema = {"$defs": definitions, "$ref": "#/$defs/" + fixture["definition"]}
        errors = list(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(
                fixture["value"]
            )
        )
        check(
            (not errors) == fixture["valid"],
            f"Web UI shape {fixture['name']}: {[error.message for error in errors]}",
        )

    paths = load("openapi.json")["paths"]
    project = "/v1/tenants/{tenant_id}/projects/{application_project_id}"
    run = project + "/runs/{id}"
    schema_prefix = "schemas/domain.schema.json#/$defs/"
    for suffix, definition in [
        ("messages", "ConversationPage"),
        ("inputs", "RunInputPage"),
        ("actions", "ActionPage"),
        ("resources", "ResourcePage"),
    ]:
        operation = paths[run + "/" + suffix]["get"]
        check(
            operation["responses"]["200"]["content"]["application/json"]["schema"]
            == {"$ref": schema_prefix + definition}
            and operation["x-access-permissions"] == ["project.runs.read"]
            and {item["name"] for item in operation["parameters"]}
            >= {"tenant_id", "application_project_id", "id", "cursor", "limit"},
            f"Run {suffix} projection must be typed, scoped and paginated",
        )

    stream = paths[run + "/events"]["get"]
    content = stream["responses"]["200"]["content"]["text/event-stream"]
    check(
        content["x-event-schema"] == {"$ref": schema_prefix + "RunEvent"}
        and content["x-control-schemas"]["snapshot"] == {"$ref": schema_prefix + "Run"}
        and content["x-control-schemas"]["reset_required"]
        == {"$ref": schema_prefix + "RunStreamReset"},
        "Standalone Run stream cannot borrow Case snapshots/events",
    )
    check(
        {"events_cursor", "cleanup_pending", "wait_reason", "authorization", "steering"}
        <= set(definitions["Run"]["required"]),
        "Run workspace reconstructs current state",
    )
    resume = paths[run + "/resume-authorization"]["post"]
    check(
        resume["requestBody"]["content"]["application/json"]["schema"]
        == {"$ref": schema_prefix + "RunResumeAuthorization"}
        and resume["responses"]["202"]["content"]["application/json"]["schema"]
        == {"$ref": schema_prefix + "CommandReceipt"}
        and resume["x-idempotency"] == "API-IDEMPOTENCY"
        and resume["x-status-operation"] == "get_command_receipt"
        and set(resume["x-access-permissions"])
        == {"project.runs.read", "project.runs.create", "project.models.use", "project.agents.read"}
        and {p["name"] for p in resume["parameters"] if p.get("required")}
        >= {"tenant_id", "application_project_id", "id", "Idempotency-Key", "X-CSRF-Token"},
        "Standalone authorization resume needs scoped authority and a durable command receipt",
    )
    input_operation = paths[run + "/messages"]["post"]
    check(
        input_operation["x-idempotency"] == "API-IDEMPOTENCY"
        and input_operation["x-status-operation"] == "get_run_input"
        and input_operation["responses"]["202"]["content"]["application/json"]["schema"]
        == {"$ref": schema_prefix + "RunInputReceipt"},
        "Additional input needs durable admission and disposition, not optimistic success",
    )
    attention = paths[project + "/attention"]["get"]
    check(
        set(attention["x-access-permissions"]) == {"project.runs.read", "approval.decide"}
        and attention["x-access-match"] == "any",
        "Approver-only attention must not require ambient Run access",
    )
    review_download = paths["/v1/actions/{id}/review-artifacts/{artifact_id}/content"]["get"]
    check(
        review_download["x-access-permissions"] == ["approval.decide"]
        and "ActionPreview.review_artifact_ids" in review_download["x-authorization"]
        and "review_artifact_ids" in definitions["ActionPreview"]["properties"]
        and {p["name"] for p in review_download["parameters"] if p.get("required")}
        >= {"id", "artifact_id", "proposal_digest", "preview_digest"},
        "Independent approver evidence requires exact action/digest/artifact binding",
    )
    for path in ["/v1/actions/{id}", "/v1/resources/{id}", "/v1/artifacts/{id}/content"]:
        operation = paths[path]["get"]
        check(
            "project.runs.read" in operation["x-access-permissions"]
            and "case-linked" in operation["x-authorization"],
            f"Standalone resource read must retain case/source scope: {path}",
        )

    expected = {f"UI-{index:02}" for index in range(1, 13)}
    acceptance = {item["id"]: item for item in load("acceptance.json")["tests"]}
    gate = next(item for item in load("compatibility.json")["gates"] if item["id"] == "Q-WEB-UI")
    check(
        set(gate["acceptance_ids"]) == expected
        and gate["status"] == "not-run"
        and all(acceptance[ident]["status"] == "not-run" for ident in expected),
        "UI design checks never promote runtime evidence",
    )
