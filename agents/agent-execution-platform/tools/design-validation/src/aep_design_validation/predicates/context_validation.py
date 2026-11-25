"""Static context contract oracles over synthetic observations, not a service."""

import copy
import json

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def scenario_errors(state, policy):
    """Compare declared outcomes with independent synthetic inputs and limits."""
    errors = set()
    admission = state["admission"]
    duplicate = admission["prior_digest"] == admission["digest"]
    if admission["prior_digest"] is not None:
        if duplicate:
            if (
                admission["outcome"] != "accepted"
                or admission["receipt"] != admission["prior_receipt"]
                or admission["receipt_body"] != admission["prior_receipt_body"]
                or admission["after_revision"] != admission["current_revision"]
            ):
                errors.add("DUPLICATE_ADMISSION")
        elif admission["outcome"] != "conflict":
            errors.add("IDEMPOTENCY_CONFLICT")
    elif admission["expected_revision"] != admission["current_revision"]:
        if admission["outcome"] != "conflict":
            errors.add("STALE_PROPOSAL")
    elif (
        admission["outcome"] != "accepted"
        or admission["after_revision"] != admission["current_revision"] + 1
    ):
        errors.add("REVISION_TRANSITION")
    if admission["outcome"] == "conflict" and (
        admission["after_revision"] != admission["current_revision"]
    ):
        errors.add("CONFLICT_MUTATION")
    lifecycle = state["lifecycle"]
    identities = {}
    for event in lifecycle["events"]:
        key = tuple(event[k] for k in ("task", "execution", "kind", "revision"))
        if key in identities and identities[key] != event["digest"]:
            errors.add("LIFECYCLE_CONFLICT")
        identities[key] = event["digest"]
    if lifecycle["committed_transitions"] != len(identities):
        errors.add("LIFECYCLE_DUPLICATE")
    if state["binding"] != state["authenticated_binding"]:
        errors.add("CONTEXT_SCOPE")
    if state["checkpoint_writer"] not in {"controller", "workers"}:
        errors.add("CHECKPOINT_AUTHORITY")
    projection = state["projection"]
    if (
        projection["manifest_progress_sequence"] != projection["canonical_progress_sequence"]
        or projection["read_snapshot_revision"] != projection["manifest_revision"]
    ):
        errors.add("PROGRESS_SNAPSHOT_BINDING")
    if state["model_dispatch"] and (
        projection["prepared_progress_sequence"] != projection["canonical_progress_sequence"]
    ):
        errors.add("STALE_PROGRESS_PREPARATION")
    if (
        len({projection[k] for k in ("receipt_revision", "brief_revision", "manifest_revision")})
        != 1
        or projection["checkpoint_binding"] != projection["manifest_binding"]
        or projection["checkpoint_input"] != projection["manifest_input"]
    ):
        errors.add("PROJECTION_BINDING")
    if not set(projection["verified_receipts"]) <= set(projection["canonical_verified_receipts"]):
        errors.add("UNVERIFIED_PROGRESS")
    lineage = state["lineage"]
    # Actual producing inputs and their transitive parents are independent of citations.
    required = set(lineage["actual_inputs"]) | set(lineage["transitive_inputs"])
    if not required <= set(lineage["recorded_dependencies"]):
        errors.add("INCOMPLETE_LINEAGE")
    if lineage["served_or_reused"] and (
        not lineage["complete"]
        or required & set(lineage["revoked_dependencies"])
        or not required <= set(lineage["currently_authorized_dependencies"])
    ):
        errors.add("INELIGIBLE_CONTEXT")
    reference = state["dependency_reference"]
    if reference != state["owner_reference"]:
        errors.add("CONTEXT_REFERENCE_BINDING")
    if reference["tenant_id"] != state["authorized_reference_tenant"]:
        errors.add("CONTEXT_REFERENCE_TENANT")
    if state["model_dispatch"] and not state["required_stages_current"]:
        errors.add("CONTEXT_STAGE_REQUIRED")
    if state["model_dispatch"] and state["compiler_inside_execution_workspace"]:
        errors.add("CONTEXT_OWNER_UNTRUSTED")
    brief = state["brief"]
    if state["model_dispatch"] and brief["outcome"] != "ready":
        errors.add("BLOCKED_CONTEXT_DISPATCH")
    if brief["outcome"] == "ready":
        if not set(brief["required_fields"]) <= set(brief["included_fields"]):
            errors.add("MANDATORY_OMISSION")
        if brief["mandatory_tokens"] > policy["brief_max_tokens"]:
            errors.add("MANDATORY_OVERFLOW")
        if not brief["required_state_available"]:
            errors.add("REQUIRED_STATE_UNAVAILABLE")
        if brief["observed_total_tokens"] > policy["brief_max_tokens"]:
            errors.add("BRIEF_BUDGET")
    elif brief["body_delivered"]:
        errors.add("BLOCKED_CONTEXT_DELIVERED")
    if (
        brief["outcome"] != "blocked_overflow"
        and brief["mandatory_tokens"] > policy["brief_max_tokens"]
    ):
        errors.add("MANDATORY_OVERFLOW")
    if brief["omitted_optional_count"] and brief["completeness"] != "optional_omitted":
        errors.add("MISLEADING_COMPLETENESS")
    if brief["declared_tokens"] != brief["observed_total_tokens"]:
        errors.add("TOKEN_ACCOUNTING")
    artifact = state["artifact"]
    if artifact["served"]:
        if (
            artifact["requested_reference"] != artifact["registered_reference"]
            or not artifact["currently_authorized"]
            or not artifact["task_member"]
        ):
            errors.add("ARTIFACT_AUTHORIZATION")
        if artifact["cursor"] is not None and (
            artifact["cursor"] != artifact["expected_cursor"] or artifact["cursor_expired"]
        ):
            errors.add("ARTIFACT_CURSOR")
    if artifact["cursor_rejected"] and artifact["scan_started"]:
        errors.add("CURSOR_SCAN_BYPASS")
    response = artifact["response"]
    # These component token observations stand for a qualified tokenizer in runtime trials.
    tokens = sum(response["observed_token_parts"])
    wire_bytes = len(response["serialized_envelope"].encode("utf-8"))
    if tokens > policy["artifact_max_tokens"] or wire_bytes > policy["artifact_max_bytes"]:
        errors.add("ARTIFACT_OUTPUT_BUDGET")
    if response["declared_tokens"] != tokens or response["declared_bytes"] != wire_bytes:
        errors.add("ARTIFACT_ACCOUNTING")
    if (
        artifact["scanned_bytes"] > policy["artifact_scan_max_bytes"]
        or artifact["elapsed_ms"] > policy["artifact_scan_deadline_ms"]
    ):
        errors.add("ARTIFACT_SCAN_BUDGET")
    if not artifact["scan_exhausted"] and response["complete"]:
        errors.add("MISLEADING_COMPLETENESS")
    if not artifact["storage_succeeded"] and (
        artifact["original_output_returned"] or response["outcome"] != "unavailable"
    ):
        errors.add("UNSAFE_STORAGE_FALLBACK")
    child = state["child"]
    if not set(child["required_constraints"]) <= set(child["reported_constraints"]):
        errors.add("CHILD_CONSTRAINT_OMISSION")
    if child["verified_success"] and not child["independent_receipt"]:
        errors.add("CHILD_UNSUPPORTED_SUCCESS")
    return errors


def validate_context(root, load, domain, check):
    """Check source wiring and focused schema/semantic controls without runtime I/O."""
    policy_record = load("context-policy.json")
    policy = policy_record["defaults"]
    fixtures = load("fixtures/context.json")

    def valid(definition, value):
        return Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition},
            format_checker=FormatChecker(),
        ).is_valid(value)

    check(valid("TaskContextPolicy", policy), "Context default policy shape")
    check(policy["brief_target_tokens"] <= policy["brief_max_tokens"], "Context target within cap")
    check(
        set(policy_record["required_stages"])
        == {
            "admission",
            "before_model_dispatch",
            "after_tool_results",
            "after_steering",
            "after_child_results",
            "checkpoint_reconstruction",
        },
        "Mandatory compiler lifecycle",
    )
    for fixture in fixtures["schema_fixtures"]:
        check(
            valid(fixture["definition"], fixture["value"]) == fixture["expected_valid"],
            "Context schema " + fixture["name"],
        )
    for case in fixtures["cases"]:
        state = copy.deepcopy(fixtures["base"])
        for patch in case["patches"]:
            parent = state
            for key in patch["path"][:-1]:
                parent = parent[key]
            parent[patch["path"][-1]] = patch["value"]
        actual = scenario_errors(state, policy)
        check(
            actual == set(case["expected_errors"]),
            f"Context scenario {case['name']}: {sorted(actual)}",
        )
    api = load("openapi.json")
    operations = {
        op["operationId"]: op for methods in api["paths"].values() for op in methods.values()
    }
    surfaces = load("capabilities.json")["context_interfaces"]
    expected = {
        "task-context": {
            "get_task_context",
            "propose_task_working_state",
            "list_task_observations",
        },
        "evidence-artifacts": {"search_evidence_artifact", "get_evidence_artifact_excerpt"},
    }
    check({s["profile_id"] for s in surfaces} == set(expected), "Context profile coverage")
    for surface in surfaces:
        check(
            {t["name"] for t in surface["tools"]} == expected[surface["profile_id"]],
            "Context exact tools " + surface["profile_id"],
        )
        for tool in surface["tools"]:
            check(
                tool["input_definition"] in domain["$defs"]
                and tool["output_definition"] in domain["$defs"],
                "Context tool schema closure",
            )
            op = operations.get(tool["operation_id"], {})
            request = (
                op.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            output = (
                op.get("responses", {})
                .get("200", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            proposal = tool["name"] == "propose_task_working_state"
            check(
                tool["read_only_hint"] != proposal
                and tool["effect_class"] == ("control" if proposal else "passive_read"),
                "Context mutation classification",
            )
            if tool["name"] == "list_task_observations":
                queries = {p["name"]: p["schema"] for p in op["parameters"] if p["in"] == "query"}
                check(
                    queries == domain["$defs"]["TaskObservationListInput"]["properties"],
                    "Observation tool input maps exactly to bounded GET parameters",
                )
            elif tool["name"] != "get_task_context":
                definition = "TaskWorkingStateProposal" if proposal else tool["input_definition"]
                check(
                    request.get("$ref") == "schemas/domain.schema.json#/$defs/" + definition,
                    "Context MCP-to-HTTP request mapping",
                )
            check(
                output.get("$ref")
                == "schemas/domain.schema.json#/$defs/" + tool["output_definition"],
                "Context MCP-to-HTTP response mapping",
            )
    checkpoint = api["paths"]["/internal/v1/tasks/{id}/checkpoints"]["post"]
    check(
        set(checkpoint["x-allowed-callers"]) == {"controller", "workers"},
        "Checkpoint ingress excludes proposal runner",
    )
    proposal_fields = set(domain["$defs"]["TaskWorkingStateProposal"]["properties"])
    check(
        proposal_fields
        == {"schema_version", "expected_revision", "claims", "supersedes_claim_ids"},
        "Proposal has no authority fields",
    )
    check(
        domain["$defs"]["TaskContextDependency"]["properties"]["reference"]
        == {"$ref": "#/$defs/ExternalEvidenceReference"},
        "Canonical context owner reference",
    )
    roles = load("support-agent-skills/catalog.json")["roles"]
    for role in roles:
        check(
            "support-context-management" in role["required_skills"]
            and {"task-context", "evidence-artifacts"} <= set(role["tool_profiles"]),
            "Required context capability " + role["role_id"],
        )
    for profile in load("capabilities.json")["tool_profiles"]:
        if profile["profile_id"] in expected:
            check(not profile["root_only"], "Context profile usable without root delegation")
    for fixture in load("fixtures/domain.json")["fixtures"]:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            spec = fixture["value"]["spec"]
            cfg = spec["task_context"]
            check(
                cfg["brief_target_tokens"] <= cfg["brief_max_tokens"], "Deployment context budget"
            )
            check(
                cfg["model_profile_id"]
                in {m["profile_id"] for m in spec["model_profiles"] if m["role_ids"]},
                "Context tokenizer model binding",
            )
    skill = root / "contracts/support-agent-skills/skills/support-context-management/SKILL.md"
    check(skill.is_file(), "Required context skill exists")
    check(
        json.loads((root / "contracts/context-policy.json").read_text())["status"]
        == "design-candidate-not-deployed",
        "Context policy is not runtime proof",
    )
