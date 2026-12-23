"""Read-only deployment composition checks; no rendering, crypto or cluster access."""

import copy

from aep_deployment.plan import (
    graph_errors,
    plan_errors,
    protected_control_deployment_errors,
    resource_sharing_errors,
)
from aep_deployment.plan import (
    resource_key as resource_key,
)
from aep_deployment.plan import (
    upgrade_errors as upgrade_errors,
)


def catalog_errors(catalog, packaging):
    units = {u["id"]: u for u in catalog["units"]}
    workloads = {w["id"]: w for w in packaging["workloads"]}
    families = {a["id"]: a for a in packaging["artifacts"]}
    errors = resource_sharing_errors(catalog) + protected_control_deployment_errors(catalog)
    if len(units) != len(catalog["units"]):
        errors.append("DEP_UNIT_DUPLICATE")
    covered = {w for u in units.values() for w in u["workload_ids"]}
    excluded = set(catalog["excluded_workload_ids"])
    if covered & excluded or covered | excluded != workloads.keys():
        errors.append("DEP_WORKLOAD_COVERAGE")
    if [
        u["id"] for u in units.values() for w in u["workload_ids"] if w == "knowledge-read-mcp"
    ] != ["core"]:
        errors.append("DEP_KNOWLEDGE_READER_OWNER")
    for workload, owner in [("runner", "runtime-content"), ("sandbox", "runtime-content")]:
        owners = [u["id"] for u in units.values() for w in u["workload_ids"] if w == workload]
        if owners != [owner]:
            errors.append("DEP_RUNTIME_OWNER")
    if (
        units.get("workers", {}).get("namespace_role") != "control"
        or units.get("runtime-content", {}).get("namespace_role") != "control"
    ):
        errors.append("DEP_RUNTIME_NAMESPACE_ROLE")
    graph = {key: set(u["needs"] + u["optional_needs"]) for key, u in units.items()}
    errors += graph_errors(graph, "DEP_RECIPE")
    for u in units.values():
        if any(units[n]["phase"] > u["phase"] for n in graph[u["id"]] if n in units):
            errors.append("DEP_PHASE_ORDER")
        if any(
            workloads[w]["chart_id"] != u["chart_id"]
            for w in u["workload_ids"]
            if w in workloads and workloads[w]["chart_id"]
        ):
            errors.append("DEP_CHART_OWNER")
        if (u["kind"] in {"release", "component", "connector", "operation"}) != (
            u["chart_id"] is not None
        ):
            errors.append("DEP_CHART_OWNER")
        if u["chart_id"] is not None and any(
            workloads[w]["kind"] == "Pod" and workloads[w]["owner"] == "controller"
            for w in u["workload_ids"]
            if w in workloads
        ):
            errors.append("DEP_RUNTIME_OWNER")
        profile = {
            "release": "upstream",
            "component": "central",
            "connector": "connector",
            "operation": "lifecycle",
        }.get(u["kind"])
        if u["release_profile"] != profile or (
            profile in {"central", "connector", "lifecycle"} and u["chart_id"] != "chart:aep"
        ):
            errors.append("DEP_CHART_OWNER")
        if profile == "upstream" and u["chart_id"].startswith("chart:aep"):
            errors.append("DEP_CHART_OWNER")
    for row in catalog["required_artifact_dependencies"]:
        if row["catalog_id"] not in families or not set(row["requires"]) <= families.keys():
            errors.append("DEP_BUILD_REFERENCE")
    return sorted(set(errors))


def validate_deployment(contracts, domain, check):
    """Validate full synthetic compositions and focused negative mutations."""
    import hashlib
    import json

    from jsonschema import FormatChecker

    from ..schemas import validator as Draft202012Validator
    from .deployment_fixture_support import apply_patches, synthetic_context
    from .packaging_validation import release_errors

    def load(path):
        return json.loads((contracts / path).read_text())

    catalog = load("deployment.json")
    packaging = load("packaging.json")
    Draft202012Validator(load("schemas/deployment.schema.json")).validate(catalog)
    check(not catalog_errors(catalog, packaging), "Deployment recipe references and ordering")
    catalog_digest = hashlib.sha256((contracts / "deployment.json").read_bytes()).hexdigest()
    base = load("fixtures/packaging.json")["base"]["manifest"]
    profile = next(
        row["value"]
        for row in load("fixtures/domain.json")["fixtures"]
        if row["name"] == "DeploymentProfile-valid"
    )
    check(base["deployment_catalog_digest"] == catalog_digest, "Deployment catalog digest")
    plan_schema = Draft202012Validator(load("schemas/deployment-plan.schema.json"))
    manifest_schema = Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/ReleaseManifest"},
        format_checker=FormatChecker(),
    )
    settings_schema = Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/InstallationSettings"}
    )
    service_schema = Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/ServiceBinding"}
    )
    integration_schema = Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/IntegrationProfile"}
    )
    plan_definitions = load("schemas/deployment-plan.schema.json")["$defs"]
    observed_schema = Draft202012Validator(
        {"$defs": plan_definitions, "$ref": "#/$defs/ObservedResource"}
    )
    fixture_document = load("fixtures/deployment.json")
    for case in fixture_document["catalog_cases"]:
        context = {"catalog": copy.deepcopy(catalog)}
        apply_patches(context, case["patches"])
        check(
            catalog_errors(context["catalog"], packaging) == sorted(case["expected_codes"]),
            "Deployment catalog mutation " + case["name"],
        )
    fixtures = fixture_document["cases"]
    check(len({case["name"] for case in fixtures}) == len(fixtures), "Deployment fixture names")
    for case in fixtures:
        context = synthetic_context(
            packaging, catalog, base, case["profile"], catalog_digest, profile=profile
        )
        apply_patches(context, case["patches"])
        issues = list(plan_schema.iter_errors(context["plan"]))
        issues.extend(settings_schema.iter_errors(context["selection"]["installation"]))
        for service in context["selection"]["services"]:
            issues.extend(service_schema.iter_errors(service))
        for integration in context["selection"]["integration_profiles"]:
            issues.extend(integration_schema.iter_errors(integration))
        for resource in context["observed_resources"]:
            issues.extend(observed_schema.iter_errors(resource))
        for manifest in context["manifests"].values():
            issues.extend(manifest_schema.iter_errors(manifest))
        check(
            (not issues) == case["expected_shape_valid"],
            f"Deployment shape {case['name']}: {[e.message for e in issues]}",
        )
        if issues:
            continue
        codes = plan_errors(
            context["plan"],
            catalog,
            packaging,
            context["manifests"],
            context["selection"],
            context["observed_resources"],
        )
        for manifest in context["manifests"].values():
            codes = sorted(set(codes + release_errors(manifest, packaging)))
        check(
            codes == sorted(case["expected_codes"]), f"Deployment semantics {case['name']}: {codes}"
        )
