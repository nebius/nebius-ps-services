"""Pure complete-plan predicates and resource ownership normalization.

No rendering, target discovery, signature verification or apply authority lives
here. The full compiler supplies qualified scopes, selected instances and grants;
the apply owner must re-observe actual resources under its deployment lock.
"""

from collections import Counter
from collections.abc import Mapping
from math import isfinite
from re import fullmatch
from types import MappingProxyType

RESOURCE_FIELDS = ("cluster_binding", "api_group", "kind", "namespace", "name")
OWNER_FIELDS = (
    "owner_instance_id",
    "owner_deployment_id",
    "owner_id",
    "owner_release_name",
    "owner_release_namespace",
)
INSTANCE_FIELDS = frozenset(
    {
        "instance_id",
        "unit_id",
        "mode",
        "cluster_binding",
        "namespace",
        "release_name",
        "owner_id",
        "ownership_evidence_ref",
        "release_manifest_digest",
        "artifact_bindings",
        "values_digest",
        "needs",
        "postcondition_ids",
        "site_binding_id",
        "configuration_digest",
        "build_id",
    }
)
OPERATOR_UNITS = frozenset({"cnpg", "barman", "certificates", "kafka-operator"})


def _record(value, fields=None):
    if not isinstance(value, Mapping) or (fields is not None and set(value) != set(fields)):
        raise ValueError("schema")
    return value


def _rows(value):
    if not isinstance(value, tuple) or len(value) > 100_000:
        raise ValueError("schema")
    return value


def _text(value, *, empty=False, maximum=512):
    if (
        not isinstance(value, str)
        or (not value and not empty)
        or len(value) > maximum
        or any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value)
    ):
        raise ValueError("schema")
    return value


def _key(row):
    return tuple(
        _text(
            row[field],
            empty=field in {"api_group", "namespace"},
            maximum=253 if field in {"api_group", "namespace"} else 512,
        )
        for field in RESOURCE_FIELDS
    )


def _bounded_render(value):
    """Bound the entire supplied render tree, including ignored object payloads."""
    nodes, size = 0, 0
    active = set()

    def visit(item, depth):
        nonlocal nodes, size
        nodes += 1
        if depth > 32 or nodes > 100_000:
            raise ValueError("json_limit")
        if isinstance(item, (Mapping, tuple)):
            if id(item) in active:
                raise ValueError("json_shape")
            active.add(id(item))
            if isinstance(item, Mapping):
                for key, child in item.items():
                    _text(key)
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
            active.remove(id(item))
        elif isinstance(item, str):
            try:
                size += len(item.encode("utf-8"))
            except UnicodeError:
                raise ValueError("json_encoding") from None
        elif (
            item is not None
            and not isinstance(item, (bool, int, float))
            or isinstance(item, float)
            and not isfinite(item)
        ):
            raise ValueError("json_shape")
        if size > 1024 * 1024:
            raise ValueError("json_limit")

    visit(value, 0)


def _index(rows, field):
    result = {}
    for row in _rows(rows):
        key = _text(_record(row)[field])
        if key in result:
            raise ValueError("resource_identity")
        result[key] = row
    return result


def normalize_owned_resources(
    *, profile, deployment_id, instances, rendered, cluster_owners, observations
):
    """Return immutable sorted resource identities, or one fixed ValueError code.

    Input arrays are tuples and records implement Mapping. Full profile/catalog
    validation belongs to the compiler; this boundary checks consumed scope and
    ownership fields. A missing observation permits offline structure only.
    """
    try:
        return _normalize(profile, deployment_id, instances, rendered, cluster_owners, observations)
    except (KeyError, TypeError, IndexError):
        raise ValueError("schema") from None


def _normalize(profile, deployment_id, instances, rendered, cluster_owners, observations):
    spec = _record(_record(profile)["spec"])
    metadata = _record(profile["metadata"])
    if _text(deployment_id) != _text(metadata["name"]):
        raise ValueError("resource_ownership")
    deployment_owner = _text(metadata["owner"])
    cluster = _text(spec["cluster_binding"])
    namespaces = _record(spec["namespace_bindings"])
    static_namespaces = {_text(name, maximum=253) for name in namespaces.values()}
    if not static_namespaces or len(static_namespaces) != len(namespaces):
        raise ValueError("resource_scope")
    dynamic_prefix = _text(_record(spec["project_execution"])["namespace_prefix"])
    installation = _record(spec["installation"])
    operators = _index(installation["operators"], "unit_id")
    sites = _index(installation["kubernetes_sites"], "site_binding_id")
    if set(operators) - OPERATOR_UNITS:
        raise ValueError("resource_ownership")
    owners = _index(instances, "instance_id")
    for owner in owners.values():
        _record(owner, INSTANCE_FIELDS)
        for field in ("unit_id", "cluster_binding", "owner_id"):
            _text(owner[field])
        for field in ("namespace", "release_name"):
            _text(owner[field], empty=True)
        if owner["mode"] not in {"install", "reuse", "reference"}:
            raise ValueError("schema")

    def authorized(owner):
        if owner["mode"] == "reference":
            raise ValueError("resource_ownership")
        # The project controller reserves this range on the installation cluster.
        # A remote site's explicit namespace belongs to that separate target.
        if owner["cluster_binding"] == cluster and (
            owner["namespace"] == dynamic_prefix
            or owner["namespace"].startswith(dynamic_prefix + "-")
        ):
            raise ValueError("resource_scope")
        unit, site = owner["unit_id"], owner["site_binding_id"]
        if site is not None:
            _text(site)
            binding = sites.get(site)
            if (
                unit != "site-connector"
                or binding is None
                or any(
                    owner[field] != binding[field]
                    for field in ("cluster_binding", "namespace", "release_name")
                )
            ):
                raise ValueError("resource_scope")
        elif unit == "site-connector" or owner["cluster_binding"] != cluster:
            raise ValueError("resource_scope")
        elif unit in OPERATOR_UNITS:
            binding = operators.get(unit)
            if binding is None or any(
                owner[field] != binding[field]
                for field in ("mode", "namespace", "release_name", "owner_id")
            ):
                raise ValueError("resource_ownership")
            return
        elif owner["namespace"] not in static_namespaces:
            raise ValueError("resource_scope")
        if owner["owner_id"] != deployment_owner:
            raise ValueError("resource_ownership")
        if unit == "foundation" and owner["namespace"] != namespaces["control"]:
            raise ValueError("resource_scope")

    grants = _record(cluster_owners)
    for key, owner_id in grants.items():
        if not isinstance(key, tuple) or len(key) != len(RESOURCE_FIELDS):
            raise ValueError("schema")
        _key(dict(zip(RESOURCE_FIELDS, key, strict=True)))
        owner = owners[_text(owner_id)]
        authorized(owner)
        if (
            key[3]
            or key[0] != owner["cluster_binding"]
            or owner["unit_id"] not in OPERATOR_UNITS | {"foundation"}
        ):
            raise ValueError("resource_ownership")
        if key[1:3] == ("", "Namespace"):
            allowed = (
                static_namespaces - {namespaces["control"]}
                if owner["unit_id"] == "foundation"
                else {owner["namespace"]}
            )
            if (
                key[4] not in allowed
                or key[4] == dynamic_prefix
                or key[4].startswith(dynamic_prefix + "-")
            ):
                raise ValueError("resource_scope")

    rendered = _record(rendered, {"objects", "kind_scopes"})
    scopes = _record(rendered["kind_scopes"])
    for gvk, scope in scopes.items():
        if not isinstance(gvk, tuple) or len(gvk) != 3:
            raise ValueError("schema")
        for index, value in enumerate(gvk):
            _text(value, empty=index == 0)
        if scope not in {"Namespaced", "Cluster"}:
            raise ValueError("resource_scope")
    _bounded_render(rendered["objects"])
    resources = {}

    def add(obj, owner_id):
        obj = _record(obj)
        api_version, kind = _text(obj["apiVersion"]), _text(obj["kind"])
        if api_version == "v1" and kind == "List":
            for item in _rows(obj["items"]):
                add(item, owner_id)
            return
        parts = api_version.split("/")
        if len(parts) not in (1, 2) or not all(parts):
            raise ValueError("schema")
        group, version = ("", parts[0]) if len(parts) == 1 else parts
        owner = owners[owner_id]
        authorized(owner)
        meta = _record(obj["metadata"])
        key = _key(
            {
                "cluster_binding": owner["cluster_binding"],
                "api_group": group,
                "kind": kind,
                "namespace": meta.get("namespace", ""),
                "name": meta["name"],
            }
        )
        scope = scopes.get((group, version, kind))
        if scope == "Namespaced":
            allowed_namespaces = {owner["namespace"]}
            if (
                owner["unit_id"] == "foundation"
                and owner["mode"] == "install"
                and owner["site_binding_id"] is None
                and (group, version, kind)
                in {("", "v1", "ResourceQuota"), ("networking.k8s.io", "v1", "NetworkPolicy")}
            ):
                from aep_deployment.foundation import _validate_static_namespaces

                if set(namespaces) != {
                    "control",
                    "integrations",
                    "data",
                    "temporal",
                    "observability",
                }:
                    raise ValueError("resource_scope")
                try:
                    _validate_static_namespaces(spec)
                except ValueError:
                    raise ValueError("resource_scope") from None
                allowed_namespaces = static_namespaces
            if not key[3] or key[3] not in allowed_namespaces:
                raise ValueError("resource_scope")
        elif scope == "Cluster":
            if key[3]:
                raise ValueError("resource_scope")
            if grants.get(key) != owner_id:
                raise ValueError("resource_ownership")
        else:
            raise ValueError("resource_scope")
        if key in resources:
            raise ValueError("resource_identity")
        resources[key] = owner_id

    for row in _rows(rendered["objects"]):
        _record(row, {"owner_instance_id", "object"})
        owner_id = _text(row["owner_instance_id"])
        authorized(owners[owner_id])
        add(row["object"], owner_id)

    if observations is not None:
        observations = _record(
            observations,
            {
                "cluster_binding",
                "observed_resources",
                "api_capabilities",
                "schema_digests",
            },
        )
        target = _text(observations["cluster_binding"])
        if any(key[0] != target for key in resources):
            raise ValueError("resource_scope")
        # The full compiler interprets capability/schema evidence. This kernel
        # bounds it without inventing an element schema or claiming qualification.
        for field in ("api_capabilities", "schema_digests"):
            _bounded_render(_rows(observations[field]))
        observed_keys = set()
        for row in _rows(observations["observed_resources"]):
            _record(row, {*RESOURCE_FIELDS, *OWNER_FIELDS, "resource_uid"})
            key = _key(row)
            _text(row["resource_uid"])
            for field in OWNER_FIELDS:
                _text(row[field], empty=field in {"owner_release_name", "owner_release_namespace"})
            if key[0] != target:
                raise ValueError("resource_scope")
            if key in observed_keys:
                raise ValueError("resource_identity")
            observed_keys.add(key)
            if key in resources:
                owner = owners[resources[key]]
                expected = (
                    owner["instance_id"],
                    deployment_id,
                    owner["owner_id"],
                    owner["release_name"],
                    owner["namespace"],
                )
                if tuple(row[field] for field in OWNER_FIELDS) != expected:
                    raise ValueError("resource_ownership")
    return tuple(
        MappingProxyType(
            {**dict(zip(RESOURCE_FIELDS, key, strict=True)), "owner_instance_id": resources[key]}
        )
        for key in sorted(resources)
    )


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
    optional = set(settings["enabled_optional_workload_ids"])
    diagnostic_families = {"grafana": "grafana-mcp", "victoriametrics": "victoriametrics-mcp"}
    services = {row["binding_id"]: row for row in selection["services"]}
    integrations = {row["profile_id"]: row for row in selection["integration_profiles"]}
    if len(services) != len(selection["services"]) or len(integrations) != len(
        selection["integration_profiles"]
    ):
        errors.append("DEP_SELECTION_MISMATCH")
    diagnostics = set()
    for integration in integrations.values():
        workload = diagnostic_families.get(integration["mcp_server_id"])
        if workload is None:
            continue
        binding = services.get(integration["binding_id"])
        if (
            binding is None
            or binding["kind"] != "telemetry"
            or "telemetry_query_policy" not in integration
        ):
            errors.append("DEP_SELECTION_MISMATCH")
        else:
            diagnostics.add(workload)
    if (optional & set(diagnostic_families.values())) - diagnostics:
        errors.append("DEP_SELECTION_MISMATCH")
    # Product observability destinations never imply investigator targets.
    selected = baseline | optional | diagnostics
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
