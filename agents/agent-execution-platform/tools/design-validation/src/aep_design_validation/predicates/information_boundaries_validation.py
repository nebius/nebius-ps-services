"""Validate classification metadata; not secret detection or live enforcement."""

import copy
import json

from ..schemas import validator as Draft202012Validator

REQUIRED_CLASSES = {
    "product_source",
    "infrastructure_definitions",
    "deployment_identity",
    "desired_settings",
    "active_configuration",
    "application_settings",
    "human_identity",
    "authentication_verifiers",
    "credential_values",
    "desired_credential_references",
    "connection_runtime_metadata",
    "verified_tool_mirror",
    "case_records",
    "knowledge",
    "memory",
    "workflow_history",
    "evidence",
    "agent_context",
    "operational_telemetry",
    "cache_data",
    "infrastructure_state",
    "backups_and_recovery",
    "public_release_evidence",
    "private_qualification",
    "operational_contacts",
    "configuration_drafts",
    "capability_quarantine",
    "observability_metadata",
    "hosted_extension_artifacts",
}
EXACT_CUSTODY = {
    "hosted_extension_artifacts": {"objects", "application_db"},
    "product_source": {"public_git", "public_artifacts", "public_registry"},
    "infrastructure_definitions": {"private_git"},
    "operational_contacts": {"private_git", "runtime_config"},
    "public_release_evidence": {"public_git", "public_artifacts", "public_registry"},
    "private_qualification": {"objects", "application_db"},
    "configuration_drafts": {"application_db"},
    "capability_quarantine": {"objects", "application_db"},
    "observability_metadata": {"observability_db"},
    "credential_values": {"secrets", "recovery"},
    "desired_credential_references": {"private_git"},
    "connection_runtime_metadata": {"application_db"},
    "verified_tool_mirror": {"private_git"},
    "authentication_verifiers": {"application_db"},
    "case_records": {"application_db"},
    "human_identity": {"application_db"},
    "application_settings": {"application_db"},
    "active_configuration": {"application_db", "runtime_config"},
    "desired_settings": {"private_git", "runtime_config"},
    "deployment_identity": {"private_git", "runtime_config", "application_db"},
    "knowledge": {"knowledge_db", "objects"},
    "memory": {"memory_db", "objects"},
    "workflow_history": {"temporal_db"},
    "evidence": {"objects", "application_db"},
    "agent_context": {"workspaces", "objects", "application_db"},
    "operational_telemetry": {"telemetry"},
    "cache_data": {"cache"},
    "infrastructure_state": {"infrastructure_state"},
    "backups_and_recovery": {"recovery"},
}


REQUIRED_OWNER_GATES = {
    "hosted_extension_artifacts": {"EX-01", "EX-02", "EX-03", "EX-04"},
    "configuration_drafts": {"CAP-09", "CAP-10", "CAP-12"},
    "capability_quarantine": {"ADM-20", "ADM-21"},
    "observability_metadata": {"OBS-12", "OBS-14"},
    "operational_telemetry": {"OBS-05", "OBS-06", "OBS-07"},
    "cache_data": {"R-01", "R-05", "R-08"},
    "agent_context": {"G-51", "TP-14", "TP-15"},
    "backups_and_recovery": {"P-20", "P-21", "G-24", "G-50"},
}
REQUIRED_COMPONENT_CLASSES = {
    "C-05": {"configuration_drafts", "capability_quarantine"},
    "C-13": {"configuration_drafts", "capability_quarantine"},
    "C-26": {
        "product_source",
        "desired_settings",
        "operational_telemetry",
        "observability_metadata",
        "credential_values",
    },
}


def inventory_errors(catalog, component_ids, acceptance_ids):
    errors = set()
    classes = {row["id"]: row for row in catalog["information_classes"]}
    if set(classes) != REQUIRED_CLASSES or len(classes) != len(catalog["information_classes"]):
        errors.add("BOUNDARY_CLASS_COVERAGE")
    if {b["id"] for b in catalog["boundaries"]} != {
        "public_product",
        "infrastructure",
        "private_deployment",
        "postgresql",
        "public_registry",
    } or len(catalog["boundaries"]) != 5:
        errors.add("BOUNDARY_COUNT")
    coverage = catalog["component_coverage"]
    if {r["component_id"] for r in coverage} != component_ids or len(coverage) != len(
        component_ids
    ):
        errors.add("BOUNDARY_COMPONENT_COVERAGE")
    for row in coverage:
        if not set(row["information_class_ids"]) <= classes.keys():
            errors.add("BOUNDARY_UNKNOWN_CLASS")
        if not REQUIRED_COMPONENT_CLASSES.get(row["component_id"], set()) <= set(
            row["information_class_ids"]
        ):
            errors.add("BOUNDARY_COMPONENT_CLASS")
    for key, row in classes.items():
        allowed = set(row["allowed_locations"])
        prohibited = set(row["prohibited_locations"])
        if allowed & prohibited or not set(row["acceptance_ids"]) <= acceptance_ids:
            errors.add("BOUNDARY_REFERENCE")
        if not REQUIRED_OWNER_GATES.get(key, set()) <= set(row["acceptance_ids"]):
            errors.add("BOUNDARY_OWNER_GATES")
        if key in EXACT_CUSTODY and allowed != EXACT_CUSTODY[key]:
            errors.add("BOUNDARY_CUSTODY")
        if key not in {"product_source", "public_release_evidence", "verified_tool_mirror"}:
            if allowed & {"public_git", "public_artifacts", "public_registry"}:
                errors.add("BOUNDARY_CUSTODY")
            if row["environment_scope"] != "environment":
                errors.add("BOUNDARY_ENVIRONMENT")
        if key == "verified_tool_mirror" and (
            row["environment_scope"] != "neutral"
            or row["permitted_git_form"] != "verified-public-distribution"
        ):
            errors.add("BOUNDARY_CUSTODY")
        if row["permitted_git_form"] in {"references-only", "none"} and "private_git" in allowed:
            errors.add("BOUNDARY_CUSTODY")
    return errors


def validate_information_boundaries(contracts, components, acceptance_ids, check):
    def load(path):
        return json.loads((contracts / path).read_text())

    catalog = load("information-boundaries.json")
    schema = load("schemas/information-boundaries.schema.json")
    validator = Draft202012Validator(schema)
    validator.validate(catalog)
    component_ids = {row["id"] for row in components}
    check(
        not inventory_errors(catalog, component_ids, acceptance_ids),
        "Information-boundary inventory invalid",
    )
    for row in catalog["information_classes"]:
        check(
            (contracts / row["contract_ref"]).is_file(),
            "Information-boundary contract reference missing: " + row["id"],
        )
    for case in load("fixtures/information-boundaries.json")["cases"]:
        changed = copy.deepcopy(catalog)
        row = next(r for r in changed["information_classes"] if r["id"] == case["class_id"])
        row["allowed_locations"].append(case["location"])
        check(
            case["expected_code"] in inventory_errors(changed, component_ids, acceptance_ids),
            "Information-boundary negative fixture failed: " + case["name"],
        )
    for field in ("information_classes", "component_coverage", "boundaries"):
        changed = copy.deepcopy(catalog)
        changed[field].pop()
        check(
            bool(inventory_errors(changed, component_ids, acceptance_ids)),
            "Incomplete information-boundary coverage accepted: " + field,
        )
    changed = copy.deepcopy(catalog)
    changed["locations"]["public_registry"] = "public_product"
    check(bool(list(validator.iter_errors(changed))), "Registry/source boundary collapse accepted")
    changed = copy.deepcopy(catalog)
    changed["schema_version"] = 1
    check(bool(list(validator.iter_errors(changed))), "Obsolete boundary inventory accepted")
    changed = copy.deepcopy(catalog)
    changed["private_environment_roots"]["prod"] = "clusters/dev"
    check(bool(list(validator.iter_errors(changed))), "Cross-environment root accepted")
    changed = copy.deepcopy(catalog)
    changed["information_classes"][1]["environment_scope"] = "neutral"
    check(
        "BOUNDARY_ENVIRONMENT" in inventory_errors(changed, component_ids, acceptance_ids),
        "Environment-specific information accepted as shared",
    )

    for key, gates in REQUIRED_OWNER_GATES.items():
        changed = copy.deepcopy(catalog)
        row = next(r for r in changed["information_classes"] if r["id"] == key)
        row["acceptance_ids"] = [g for g in row["acceptance_ids"] if g not in gates]
        check(
            "BOUNDARY_OWNER_GATES" in inventory_errors(changed, component_ids, acceptance_ids),
            "Information class missing domain qualification accepted: " + key,
        )
    for component_id, required in REQUIRED_COMPONENT_CLASSES.items():
        changed = copy.deepcopy(catalog)
        row = next(r for r in changed["component_coverage"] if r["component_id"] == component_id)
        row["information_class_ids"] = [
            c for c in row["information_class_ids"] if c not in required
        ]
        check(
            "BOUNDARY_COMPONENT_CLASS" in inventory_errors(changed, component_ids, acceptance_ids),
            "Component missing information classes accepted: " + component_id,
        )
