"""Read-only memory contract oracles; synthetic declarations, never runtime proof."""

import copy
import json


def configuration_errors(spec):
    """Validate isolated domain bindings and compatible admitted model spaces."""
    errors = set()
    dbs = spec["domain_databases"]
    for field in (
        "owner_role",
        "runtime_role",
        "migration_role",
        "runtime_secret_ref",
        "migration_secret_ref",
        "migration_ledger",
        "object_namespace",
    ):
        if len({x[field] for x in dbs.values()}) != 3:
            errors.add("DATABASE_ISOLATION")
    roles = [x[k] for x in dbs.values() for k in ("owner_role", "runtime_role", "migration_role")]
    if len(set(roles)) != len(roles):
        errors.add("DATABASE_ISOLATION")
    secrets = [x[k] for x in dbs.values() for k in ("runtime_secret_ref", "migration_secret_ref")]
    if len(set(secrets)) != len(secrets):
        errors.add("DATABASE_ISOLATION")
    if (
        sum(x["pool_limit"] for x in dbs.values())
        + spec["capacity"]["reserved_critical_connections"]
        > spec["capacity"]["application_pool_limit"]
    ):
        errors.add("DATABASE_POOL_BUDGET")
    for domain, binding in dbs.items():
        if (
            binding["database_name"] != domain + "_db"
            or binding["runtime_database_access"] != [domain + "_db"]
            or binding["migration_database_access"] != [domain + "_db"]
        ):
            errors.add("DATABASE_ACCESS")
    models = {p["profile_id"]: p for p in spec["model_profiles"]}
    spaces = {p["embedding_space_id"]: p for p in spec["embedding_profiles"]}
    cfg = spec["memory_models"]
    ingest = models.get(cfg["ingestion_model_profile_id"])
    space = spaces.get(cfg["embedding_space_id"])
    if not ingest or ingest["service_purposes"] != ["extraction"] or ingest["role_ids"]:
        errors.add("MODEL_OWNERSHIP")
    if (
        not space
        or space["domain"] != "memory"
        or cfg["document_embedding_profile_id"] != cfg["query_embedding_profile_id"]
        or cfg["document_embedding_profile_id"] != space["model_profile_id"]
    ):
        errors.add("EMBEDDING_SPACE")
    if cfg["query_rewriting_enabled"] or cfg["reranking_enabled"]:
        errors.add("UNQUALIFIED_MODEL_STAGE")
    if {p["domain"] for p in spaces.values()} != {"knowledge", "memory"}:
        errors.add("EMBEDDING_DOMAIN")
    if len({p["physical_relation"] for p in spaces.values()}) != len(spaces):
        errors.add("EMBEDDING_DOMAIN")
    for p in spaces.values():
        model = models.get(p["model_profile_id"])
        if not model or model["protocol"] != "embeddings":
            errors.add("EMBEDDING_SPACE")
        if p["dimension_transform"] == "prefix_truncate_l2":
            if p["dimensions"] > p["source_dimensions"] or p["normalization"] != "unit_l2":
                errors.add("EMBEDDING_REPRESENTATION")
        elif p["dimensions"] != p["source_dimensions"]:
            errors.add("EMBEDDING_REPRESENTATION")
        if p["hnsw_enabled"] and p["dimensions"] > (
            2000 if p["representation"] == "vector" else 4000
        ):
            errors.add("EMBEDDING_INDEX_LIMIT")
    budget = spec["context_assembly"]
    if not 0 < budget["deadline_ms"] <= 3000 or not 0 < budget["token_limit"] <= 3000:
        errors.add("CONTEXT_BUDGET")
    return errors


def scenario_errors(state):
    """Assess declared receipts/decisions against the normative memory rules."""
    errors = set()
    access = state["access"]
    if (
        access["token_audience"] != access["surface_audience"]
        or access["required_capability"] not in access["capabilities"]
        or not access["execution_authorized"]
    ):
        errors.add("ACCESS_DENIED")
    if access["tenant"] != access["resource_tenant"]:
        errors.add("TENANT_DENIED")
    if access["application_project_id"] != access["resource_project"]:
        errors.add("PROJECT_DENIED")
    admission = state["admission"]
    same_scope = admission["idempotency_scope"] == admission["prior_scope"]
    if admission["prior_digest"] is not None and same_scope:
        if admission["input_digest"] != admission["prior_digest"]:
            if admission["outcome"] != "conflict":
                errors.add("IDEMPOTENCY_CONFLICT")
        elif admission["receipt_id"] != admission["prior_receipt_id"]:
            errors.add("DUPLICATE_ADMISSION")
    elif admission["prior_digest"] is not None and (
        admission["receipt_id"] == admission["prior_receipt_id"]
        or admission["outcome"] == "conflict"
    ):
        errors.add("CROSS_PROJECT_IDEMPOTENCY")
    lineage = state["lineage"]
    if not set(lineage["actual_model_inputs"]) <= set(lineage["recorded_dependencies"]):
        errors.add("INCOMPLETE_LINEAGE")
    if lineage["private_reasoning_retained"]:
        errors.add("PRIVATE_REASONING")
    reference, owner, cut = state["reference"], state["owner"], state["cut"]
    identity = (
        "issuer_id",
        "domain",
        "tenant_id",
        "application_project_id",
        "object_id",
        "revision_id",
        "content_digest",
        "authorization_dependency_id",
        "recorded_from_seq",
    )
    if any(reference[k] != owner[k] for k in identity):
        errors.add("FORGED_REFERENCE")
    if (
        cut["domain"] != reference["domain"]
        or cut["tenant_id"] != reference["tenant_id"]
        or cut["recovery_generation"] != reference["recovery_generation"]
        or cut["publication_seq"] < owner["recorded_from_seq"]
        or (
            owner["recorded_to_seq"] is not None
            and cut["publication_seq"] >= owner["recorded_to_seq"]
        )
    ):
        errors.add("INCOMPATIBLE_CUT")
    if state["dependent_content_served"] and (
        owner["decision"] != "authorized"
        or not owner["current_decision"]
        or owner["authorization_epoch"] != reference["authorization_epoch"]
        or owner["recovery_generation"] != reference["recovery_generation"]
    ):
        errors.add("DEPENDENCY_UNAVAILABLE")
    claim = state["claim"]
    if claim["verification_status"] == "verified" and (
        not claim["independent_assessment_id"]
        or not claim["evidence_validated"]
        or claim["basis"] in {"similarity", "temporal_order", "connectivity", "self_report"}
    ):
        errors.add("UNSUPPORTED_CAUSALITY")
    if claim["unresolved_conflict"] and claim["consequential_conclusion"]:
        errors.add("UNRESOLVED_CONFLICT")
    publication = state["publication"]
    if publication["published"] and (
        publication["denied"]
        or publication["revision"] != publication["expected_revision"]
        or publication["generation"] != publication["expected_generation"]
    ):
        errors.add("STALE_PUBLICATION")
    if publication["projection_served"] and (
        publication["denied"] or publication["projection_generation"] != publication["generation"]
    ):
        errors.add("STALE_PROJECTION")
    revocation = state["revocation"]
    if revocation["effective"]:
        if revocation["decision_after_denial"] and revocation["content_served"]:
            errors.add("REVOCATION_VIOLATION")
        if revocation["delivered_manifest"] and not revocation["invalidated_and_quiesced"]:
            errors.add("UNSAFE_RESUME")
    recovery = state["recovery"]
    if (
        recovery["restored"]
        and recovery["serving"]
        and not (
            recovery["journal_complete"]
            and recovery["journal_replayed"]
            and recovery["dependencies_reconciled"]
        )
    ):
        errors.add("RESTORE_QUARANTINE")
    context = state["context"]
    if (
        context["elapsed_ms"] > context["deadline_ms"]
        or context["deadline_ms"] > 3000
        or sum(context["pack_tokens"]) > context["token_limit"]
        or context["token_limit"] > 3000
        or context["deadline_reset"]
    ):
        errors.add("CONTEXT_BUDGET")
    temporal = state["temporal"]
    eligible = [
        a
        for a in temporal["assertions"]
        if a["recorded_from_seq"] <= temporal["resolved_cut_seq"]
        and (a["recorded_to_seq"] is None or temporal["resolved_cut_seq"] < a["recorded_to_seq"])
        and a["valid_from"] <= temporal["valid_at"]
        and (a["valid_to"] is None or temporal["valid_at"] < a["valid_to"])
    ]
    # A known cut is a sealed committed prefix. Retain eligible conflicts;
    # wall-clock timestamps and revision ID order cannot choose truth.
    if set(temporal["returned_revision_ids"]) != {a["revision"] for a in eligible}:
        errors.add("TEMPORAL_CORRECTION")
    outcome = state["action_claim"]
    if outcome["reported_state"] == "completed" and (
        outcome["evidence_kind"] == "plan" or not outcome["independent_receipt"]
    ):
        errors.add("INTENT_NOT_OUTCOME")
    derivative = state["derived_note"]
    if derivative["served"] and (
        set(lineage["actual_model_inputs"]) & set(derivative["revoked_inputs"])
    ):
        errors.add("UNCITED_DEPENDENCY_REVOKED")
    return errors


def validate_memory(contracts, domain, check):
    """Validate schemas, closure and synthetic negative controls without I/O effects."""
    from jsonschema import FormatChecker

    from ..schemas import validator as Draft202012Validator

    def load(path):
        return json.loads((contracts / path).read_text())

    fixtures = load("fixtures/memory.json")
    for fixture in fixtures["schema_fixtures"]:
        validator = Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + fixture["definition"]},
            format_checker=FormatChecker(),
        )
        valid = not list(validator.iter_errors(fixture["value"]))
        check(valid == fixture["expected_valid"], "Memory schema " + fixture["name"])
    for case in fixtures["cases"]:
        context = copy.deepcopy(fixtures["base"])
        for patch in case["patches"]:
            parent = context
            for key in patch["path"][:-1]:
                parent = parent[key]
            parent[patch["path"][-1]] = patch["value"]
        errors = scenario_errors(context)
        check(
            errors == set(case["expected_errors"]),
            f"Memory scenario {case['name']}: {sorted(errors)}",
        )
    domain_fixtures = load("fixtures/domain.json")["fixtures"]
    profile = next(
        f["value"]["spec"]
        for f in domain_fixtures
        if f["definition"] == "DeploymentProfile" and f["expected_valid"]
    )
    for case in fixtures["configuration_cases"]:
        context = copy.deepcopy(profile)
        for patch in case["patches"]:
            parent = context
            for key in patch["path"][:-1]:
                parent = parent[key]
            parent[patch["path"][-1]] = patch["value"]
        errors = configuration_errors(context)
        check(
            errors == set(case["expected_errors"]),
            f"Memory configuration {case['name']}: {sorted(errors)}",
        )
    for fixture in domain_fixtures:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            check(
                not configuration_errors(fixture["value"]["spec"]),
                "Domain database/model configuration " + fixture["name"],
            )
    capabilities = load("capabilities.json")
    surfaces = capabilities["memory_interfaces"]
    check(
        {s["profile_id"] for s in surfaces} == {"memory-read", "memory-submit"},
        "Memory surface coverage",
    )
    for field in ("audience", "runtime_identity", "credential_binding", "quota_profile"):
        check(len({s[field] for s in surfaces}) == 2, "Memory distinct " + field)
    operations = {
        op["operationId"]: op
        for path in load("openapi.json")["paths"].values()
        for method, op in path.items()
        if method in {"get", "post", "put", "delete", "patch"}
    }
    for operation_id in (
        "internal_request_memory_correction",
        "internal_request_memory_deletion",
        "internal_get_memory_request",
    ):
        operation = operations.get(operation_id, {})
        check(
            operation.get("x-owner") == "memory"
            and operation.get("x-allowed-callers") == ["api"]
            and operation.get("security") == [{"workload": []}],
            "Private memory governance owner boundary " + operation_id,
        )
    expected = {
        "memory-read": {"search_memory", "get_memory", "query_memory_relationships"},
        "memory-submit": {"submit_memory_candidate", "get_ingestion_status"},
    }
    for surface in surfaces:
        check(
            {t["name"] for t in surface["tools"]} == expected[surface["profile_id"]],
            "Memory exact tool exposure " + surface["profile_id"],
        )
        for tool in surface["tools"]:
            check(
                tool["input_definition"] in domain["$defs"]
                and tool["output_definition"] in domain["$defs"],
                "Memory tool schema " + tool["name"],
            )
            op = operations.get(tool["operation_id"], {})
            check(
                surface["component"] in op.get("x-allowed-callers", []),
                "Memory tool direct API authority " + tool["name"],
            )
    for owner in ("application", "knowledge", "memory"):
        check(
            "authorize_" + owner + "_evidence" in operations,
            "External evidence authority interface " + owner,
        )
    units = {u["id"]: u for u in load("deployment.json")["units"]}
    for owner in ("application", "knowledge", "memory"):
        check(owner + "-schema" in units["core"]["needs"], "Domain migration ordering " + owner)
    protocols = {p["id"]: p for p in load("protocols.json")["protocols"]}
    check(
        set(protocols["MEMORY-INGEST"]["states"])
        == set(
            domain["$defs"]["MemoryIngestionReceipt"]["properties"]["processing_status"]["enum"]
        ),
        "Memory admission and processing states agree",
    )
    check(protocols["MEMORY-REQUEST"]["owner"] == "memory", "Memory governance owner")
    families = load("data-model.json")["entities"]
    for family in families:
        name = family["relation_family"]
        expected_db = (
            "memory_db"
            if name.startswith(("memory.", "memory_graph."))
            else "knowledge_db"
            if name.startswith(("knowledge.", "graph."))
            else "application_db"
        )
        check(family["database"] == expected_db, "Relation database owner " + name)
