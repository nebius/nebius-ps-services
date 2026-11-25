"""Read-only deployment composition checks; no rendering, crypto or cluster access."""

import copy
from collections import Counter
from re import fullmatch


def graph_errors(nodes, code):
    """Check a closed directed graph without recursive input traversal."""
    errors = []
    if any(not deps <= nodes.keys() for deps in nodes.values()):
        errors.append(code + "_MISSING")
    pending = {key: deps & nodes.keys() for key, deps in nodes.items()}
    while pending:
        ready = {key for key, deps in pending.items() if not deps}
        if not ready:
            errors.append(code + "_CYCLE")
            break
        pending = {key: deps - ready for key, deps in pending.items() if key not in ready}
    return errors


def catalog_errors(catalog, packaging):
    units = {u["id"]: u for u in catalog["units"]}
    workloads = {w["id"]: w for w in packaging["workloads"]}
    families = {a["id"]: a for a in packaging["artifacts"]}
    errors = []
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
        if (u["kind"] in {"release", "job"}) != (u["chart_id"] is not None):
            errors.append("DEP_CHART_OWNER")
        if u["kind"] in {"release", "job"} and any(
            workloads[w]["kind"] == "Pod" and workloads[w]["owner"] == "controller"
            for w in u["workload_ids"]
            if w in workloads
        ):
            errors.append("DEP_RUNTIME_OWNER")
    for row in catalog["required_artifact_dependencies"]:
        if row["catalog_id"] not in families or not set(row["requires"]) <= families.keys():
            errors.append("DEP_BUILD_REFERENCE")
    return sorted(set(errors))


def upgrade_errors(manifest, previous, catalog, manifests):
    """Evaluate declared upgrade eligibility; no migration or quiescence proof."""
    errors = []
    units = {u["id"]: u for u in catalog["units"]}
    identities = [
        (e["from_release_manifest_digest"], e["from_data_version"])
        for e in manifest["upgrade_edges"]
    ]
    if len(identities) != len(set(identities)):
        errors.append("DEP_UPGRADE_AMBIGUOUS")
    for edge in manifest["upgrade_edges"]:
        steps = edge["ordered_unit_ids"]
        if not set(steps) <= units.keys():
            errors.append("DEP_UPGRADE_UNIT")
        if not (
            manifest["minimum_supported_data_version"]
            <= edge["to_data_version"]
            <= manifest["maximum_supported_data_version"]
        ):
            errors.append("DEP_UPGRADE_DATA")
        if edge["to_data_version"] < edge["from_data_version"]:
            errors.append("DEP_SCHEMA_DOWNGRADE")
        if edge["to_data_version"] != edge["from_data_version"] and (
            not edge["migration_checksums"]
            or not {"application-schema", "knowledge-schema", "memory-schema"} <= set(steps)
        ):
            errors.append("DEP_MIGRATION_REQUIRED")
        for i, step in enumerate(steps):
            if step in units and any(n in steps[i:] for n in units[step]["needs"]):
                errors.append("DEP_UPGRADE_ORDER")
        if "temporal" in steps and (
            "temporal-schema" not in steps
            or steps.index("temporal-schema") > steps.index("temporal")
        ):
            errors.append("DEP_UPGRADE_ORDER")
    if previous is None:
        return sorted(set(errors))
    edges = [
        e
        for e in manifest["upgrade_edges"]
        if (e["from_release_manifest_digest"], e["from_data_version"])
        == (previous["release_manifest_digest"], previous["data_version"])
    ]
    if len(edges) != 1:
        errors.append("DEP_UNSUPPORTED_UPGRADE")
    else:
        edge = edges[0]
        active = set(previous["active_build_manifest_digests"])
        predecessor = manifests.get(previous["release_manifest_digest"])
        if predecessor is None:
            errors.append("DEP_PREDECESSOR_MANIFEST")
        elif edge["rollback_policy"] == "binary_only" and not (
            predecessor["minimum_supported_data_version"]
            <= edge["to_data_version"]
            <= predecessor["maximum_supported_data_version"]
        ):
            errors.append("DEP_ROLLBACK_DATA")
        if edge["retained_build_policy"] == "coexist":
            for digest in active:
                old = manifests.get(digest)
                if old is None or not (
                    old["minimum_supported_data_version"]
                    <= edge["to_data_version"]
                    <= old["maximum_supported_data_version"]
                ):
                    errors.append("DEP_ACTIVE_BUILD_DATA")
        if (edge["retained_build_policy"] == "drain" and active) or (
            edge["retained_build_policy"] == "coexist"
            and not active <= set(edge["compatible_build_manifest_digests"])
        ):
            errors.append("DEP_ACTIVE_BUILD_INCOMPATIBLE")
        if previous["rollback_requested"] and edge["rollback_policy"] != "binary_only":
            errors.append("DEP_ROLLBACK_INELIGIBLE")
    return sorted(set(errors))


def plan_errors(plan, catalog, packaging, manifests, selection, observed_resources=()):
    """Cross-check a compiled plan against verified-input metadata supplied by caller.

    The caller must verify manifests/config bytes and observe live ownership. Passing
    this function synthetic dictionaries proves only these deterministic predicates.
    """
    errors = []
    recipes = {u["id"]: u for u in catalog["units"]}
    workloads = {w["id"]: w for w in packaging["workloads"]}
    enabled = set(plan["enabled_workload_ids"])
    baseline = {w["id"] for w in workloads.values() if w["condition"] == "baseline"}
    settings = selection["installation"]
    namespaces = selection["namespace_bindings"]
    if (
        set(namespaces) != {"control", "integrations", "data", "temporal", "observability"}
        or len(set(namespaces.values())) != 5
        or any(
            not fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", value) or len(value) > 63
            for value in namespaces.values()
        )
    ):
        errors.append("DEP_NAMESPACE_ISOLATION")
    backends = {w["id"] for w in workloads.values() if w["condition"] == "self_hosted"}
    selected = baseline | set(settings["enabled_optional_workload_ids"])
    if selection["observability_mode"] == "self_hosted":
        selected |= backends
    if enabled != selected or not enabled <= workloads.keys():
        errors.append("DEP_SELECTION_MISMATCH")
    if not baseline <= enabled:
        errors.append("DEP_BASELINE_INCOMPLETE")
    if (selection["observability_mode"] == "external" and enabled & backends) or (
        selection["observability_mode"] == "self_hosted" and not backends <= enabled
    ):
        errors.append("DEP_OBSERVABILITY_SELECTION")
    if enabled & set(catalog["excluded_workload_ids"]):
        errors.append("DEP_UNQUALIFIED_OWNER_EXCEPTION")
    operators = {o["unit_id"]: o for o in settings["operators"]}
    required_operators = {"certificates", "cnpg", "barman"}
    if selection["observability_mode"] == "self_hosted":
        required_operators.add("kafka-operator")
    if len(operators) != len(settings["operators"]) or set(operators) != required_operators:
        errors.append("DEP_OPERATOR_SELECTION")
    if any(
        not set(binding["watch_namespace_refs"]) <= namespaces.keys()
        for binding in operators.values()
    ):
        errors.append("DEP_OPERATOR_WATCH_SCOPE")
    for key in {"cnpg", "barman"} & operators.keys():
        required_scope = {"data", "temporal"}
        if selection["observability_mode"] == "self_hosted":
            required_scope.add("observability")
        if not required_scope <= set(operators[key]["watch_namespace_refs"]):
            errors.append("DEP_OPERATOR_WATCH_SCOPE")
    if bool(settings["kubernetes_sites"]) != ("site-connector" in enabled):
        errors.append("DEP_SITE_SELECTION")
    for pair in [{"temporal-ui", "codec-decoder"}, {"site-gateway", "site-connector"}]:
        if enabled & pair and not pair <= enabled:
            errors.append("DEP_OPTIONAL_CLOSURE")
    if plan["configuration_digest"] != selection["configuration_digest"]:
        errors.append("DEP_CONFIGURATION_IDENTITY")
    target = manifests.get(plan["release_manifest_digest"])
    if target is None:
        errors.append("DEP_MANIFEST_MISSING")
    else:
        if not enabled <= set(target["selected_workload_ids"]):
            errors.append("DEP_RELEASE_WORKLOAD_MISSING")
        if plan["deployment_catalog_digest"] != target["deployment_catalog_digest"]:
            errors.append("DEP_RECIPE_IDENTITY")
        errors += upgrade_errors(target, plan["upgrade_from"], catalog, manifests)
    active_units = {
        u["id"]
        for u in recipes.values()
        if not u["workload_ids"] or enabled & set(u["workload_ids"])
    }
    instances = {i["instance_id"]: i for i in plan["instances"]}
    if len(instances) != len(plan["instances"]):
        errors.append("DEP_INSTANCE_DUPLICATE")
    unit_counts = Counter(i["unit_id"] for i in instances.values())
    if set(unit_counts) != active_units:
        errors.append("DEP_UNIT_SELECTION")
    workers = [i for i in instances.values() if i["unit_id"] == "workers"]
    worker_manifests = {i["release_manifest_digest"] for i in workers}
    if workers and plan["release_manifest_digest"] not in worker_manifests:
        errors.append("DEP_CURRENT_WORKER_MISSING")
    if (
        plan["upgrade_from"]
        and not set(plan["upgrade_from"]["active_build_manifest_digests"]) <= worker_manifests
    ):
        errors.append("DEP_RETAINED_WORKER_MISSING")
    if plan["upgrade_from"]:
        retained = plan["upgrade_from"]["retained_worker_instances"]
        expected = {i["instance_id"]: i for i in retained}
        if len(expected) != len(retained) or {
            i["release_manifest_digest"] for i in retained
        } != set(plan["upgrade_from"]["active_build_manifest_digests"]):
            errors.append("DEP_RETAINED_INVENTORY")
        actual = {
            i["instance_id"]
            for i in workers
            if i["release_manifest_digest"] != plan["release_manifest_digest"]
        }
        if actual != expected.keys():
            errors.append("DEP_RETAINED_INVENTORY")
        for key, old in expected.items():
            candidate = instances.get(key)
            if (
                old["unit_id"] != "workers"
                or candidate is None
                or any(
                    candidate[k] != value
                    for k, value in old.items()
                    if k not in {"needs", "postcondition_ids"}
                )
            ):
                errors.append("DEP_RETAINED_IDENTITY")
    sites = {s["site_binding_id"]: s for s in settings["kubernetes_sites"]}
    site_instances = [i for i in instances.values() if i["unit_id"] == "site-connector"]
    if len(sites) != len(settings["kubernetes_sites"]) or Counter(
        i["site_binding_id"] for i in site_instances
    ) != Counter({key: 1 for key in sites}):
        errors.append("DEP_SITE_BINDING")
    graph = {key: set(i["needs"]) for key, i in instances.items()}
    errors += graph_errors(graph, "DEP_PLAN")
    release_keys = set()
    for instance in instances.values():
        unit = recipes.get(instance["unit_id"])
        if unit is None:
            continue
        if unit["id"] == "site-connector":
            site = sites.get(instance["site_binding_id"])
            if site is None or any(
                instance[k] != site[k] for k in ("cluster_binding", "namespace", "release_name")
            ):
                errors.append("DEP_SITE_BINDING")
        elif instance["site_binding_id"] is not None:
            errors.append("DEP_SITE_BINDING")
        if (unit["id"] == "workers") != (instance["build_id"] is not None):
            errors.append("DEP_WORKER_BUILD_ID")
        if (
            instance["release_manifest_digest"] == plan["release_manifest_digest"]
            and instance["configuration_digest"] != plan["configuration_digest"]
        ):
            errors.append("DEP_INSTANCE_CONFIGURATION")
        if unit["owner"] == "platform":
            binding = operators.get(unit["id"])
            if binding is None or any(
                instance[k] != binding[k] for k in ("mode", "namespace", "release_name", "owner_id")
            ):
                errors.append("DEP_OPERATOR_BINDING")
        elif unit["id"] != "site-connector":
            role = unit["namespace_role"]
            expected_namespace = "" if role == "none" else selection["namespace_bindings"].get(role)
            if expected_namespace is None or instance["namespace"] != expected_namespace:
                errors.append("DEP_NAMESPACE_BINDING")
        if unit["multiplicity"] == "single" and unit_counts[unit["id"]] != 1:
            errors.append("DEP_MULTIPLICITY")
        required_units = set(unit["needs"]) | (set(unit["optional_needs"]) & active_units)
        required_instances = {
            key for key, other in instances.items() if other["unit_id"] in required_units
        }
        if not required_instances <= set(instance["needs"]):
            errors.append("DEP_PREREQUISITE_MISSING")
        if not set(unit["postconditions"]) <= set(instance["postcondition_ids"]):
            errors.append("DEP_POSTCONDITION_MISSING")
        helm_owned = unit["kind"] in {"release", "job"}
        if instance["mode"] == "reuse":
            if unit["owner"] != "platform" or not instance["ownership_evidence_ref"]:
                errors.append("DEP_REUSE_OWNERSHIP")
        elif instance["mode"] != (
            "install" if helm_owned or unit["kind"] == "credential" else "reference"
        ):
            errors.append("DEP_EXECUTION_MODE")
        if helm_owned:
            if not fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", instance["release_name"]):
                errors.append("DEP_RELEASE_NAME")
            if not fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", instance["namespace"]):
                errors.append("DEP_NAMESPACE")
            if instance["values_digest"] is None:
                errors.append("DEP_VALUES_IDENTITY")
            key = (instance["cluster_binding"], instance["namespace"], instance["release_name"])
            if key in release_keys:
                errors.append("DEP_RELEASE_COLLISION")
            release_keys.add(key)
        elif instance["release_name"] or instance["values_digest"] is not None:
            errors.append("DEP_NON_HELM_RELEASE")
        if (
            unit["id"] != "site-connector"
            and instance["cluster_binding"] != plan["cluster_binding"]
        ):
            errors.append("DEP_CLUSTER_IDENTITY")
        manifest = manifests.get(instance["release_manifest_digest"])
        if manifest is None:
            errors.append("DEP_MANIFEST_MISSING")
            continue
        if instance["release_manifest_digest"] != plan["release_manifest_digest"]:
            allowed = (plan["upgrade_from"] or {}).get("active_build_manifest_digests", [])
            if unit["id"] != "workers" or instance["release_manifest_digest"] not in allowed:
                errors.append("DEP_RETAINED_MANIFEST")
        artifacts = {a["artifact_id"]: a for a in manifest["artifacts"]}
        required = {
            family
            for wid in unit["workload_ids"]
            if wid in enabled
            for family in workloads[wid]["artifact_ids"]
        }
        bindings = instance["artifact_bindings"]
        if set(bindings) != required:
            errors.append("DEP_ARTIFACT_BINDING_SET")
        for family, artifact_id in bindings.items():
            artifact = artifacts.get(artifact_id)
            if artifact is None or artifact["catalog_id"] != family:
                errors.append("DEP_EXACT_ARTIFACT_BINDING")
                continue
            closure = set()
            pending = list(artifact["dependencies"])
            while pending:
                dependency = pending.pop()
                if dependency in closure:
                    continue
                closure.add(dependency)
                if dependency in artifacts:
                    pending.extend(artifacts[dependency]["dependencies"])
            found = {artifacts[a]["catalog_id"] for a in closure if a in artifacts}
            expected = {
                a
                for row in catalog["required_artifact_dependencies"]
                if row["catalog_id"] == family
                for a in row["requires"]
            }
            if not expected <= found:
                errors.append("DEP_BUILD_CLOSURE")
    cnpg = [i for i in instances.values() if i["unit_id"] == "cnpg"]
    barman = [i for i in instances.values() if i["unit_id"] == "barman"]
    if cnpg and barman and cnpg[0]["namespace"] != barman[0]["namespace"]:
        errors.append("DEP_BARMAN_NAMESPACE")
    resource_keys = set()
    observed = {resource_key(r): r for r in observed_resources}
    if len(observed) != len(observed_resources):
        errors.append("DEP_OBSERVED_IDENTITY_AMBIGUOUS")
    for resource in plan["rendered_resources"]:
        key = resource_key(resource)
        if key in resource_keys:
            errors.append("DEP_RESOURCE_COLLISION")
        resource_keys.add(key)
        owner = instances.get(resource["owner_instance_id"])
        if owner is None or owner["mode"] != "install":
            errors.append("DEP_RESOURCE_OWNER")
        elif owner["cluster_binding"] != resource["cluster_binding"]:
            errors.append("DEP_RESOURCE_CLUSTER")
        if owner is not None:
            # Namespace membership is an upper bound, never object/RBAC authority.
            unit_id = owner["unit_id"]
            allowed_namespaces = {owner["namespace"]}
            if unit_id in {"foundation", "credentials"}:
                allowed_namespaces = set(namespaces.values())
            elif unit_id == "bootstrap-pull-credentials":
                allowed_namespaces = {binding["namespace"] for binding in operators.values()}
            elif recipes.get(unit_id, {}).get("owner") == "platform":
                binding = operators.get(unit_id)
                if binding is not None:
                    refs = set(binding["watch_namespace_refs"])
                    allowed_namespaces |= {namespaces[ref] for ref in refs if ref in namespaces}
            if resource["namespace"] and resource["namespace"] not in allowed_namespaces:
                errors.append("DEP_RESOURCE_NAMESPACE")
        if key in observed:
            prior = observed[key]
            if owner is None or (
                prior["owner_deployment_id"],
                prior["owner_id"],
                prior["owner_instance_id"],
                prior["owner_release_namespace"],
                prior["owner_release_name"],
            ) != (
                plan["deployment_id"],
                owner["owner_id"],
                resource["owner_instance_id"],
                owner["namespace"] if owner["release_name"] else "",
                owner["release_name"],
            ):
                errors.append("DEP_EXISTING_OWNER_COLLISION")
    return sorted(set(errors))


def resource_key(resource):
    return tuple(resource[k] for k in ("cluster_binding", "api_group", "kind", "namespace", "name"))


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
    check(base["deployment_catalog_digest"] == catalog_digest, "Deployment catalog digest")
    plan_schema = Draft202012Validator(load("schemas/deployment-plan.schema.json"))
    manifest_schema = Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/ReleaseManifest"},
        format_checker=FormatChecker(),
    )
    settings_schema = Draft202012Validator(
        {"$defs": domain["$defs"], "$ref": "#/$defs/InstallationSettings"}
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
        context = synthetic_context(packaging, catalog, base, case["profile"], catalog_digest)
        apply_patches(context, case["patches"])
        issues = list(plan_schema.iter_errors(context["plan"]))
        issues.extend(settings_schema.iter_errors(context["selection"]["installation"]))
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
