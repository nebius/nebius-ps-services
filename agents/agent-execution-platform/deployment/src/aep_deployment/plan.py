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
OPERATOR_UNITS = frozenset({"cnpg", "barman", "certificates", "kafka-operator"})


def protected_control_packaging_errors(packaging):
    """Fixed declaration only; no image, toolchain or runtime qualification."""
    rows = [row for row in packaging["workloads"] if row["id"] == "protected-control"]
    expected = dict(
        component_ids=["C-27"],
        artifact_ids=["image:aep-backend", "chart:aep"],
        chart_id="chart:aep",
        owner="lifecycle-jobs",
        kind="Job",
        condition="baseline",
        runtime_profile="job",
        entrypoint="/opt/aep/venv/bin/python -I -B -m ai_support.deployment_control.control_supervisor serve",
    )
    if len(rows) != 1 or any(rows[0].get(key) != value for key, value in expected.items()):
        return ["PKG_PROTECTED_CONTROL"]
    for family, kind in (
        ("image:aep-backend", "image"),
        ("chart:aep", "chart"),
        ("tool:aep-installer-toolchain", "tool"),
    ):
        artifacts = [row for row in packaging["artifacts"] if row["id"] == family]
        if len(artifacts) != 1 or (artifacts[0]["kind"], artifacts[0]["origin"]) != (
            kind,
            "first_party",
        ):
            return ["PKG_PROTECTED_CONTROL"]
    return []


def protected_control_deployment_errors(catalog):
    """Keep bootstrap after import and independent of verification/activation."""
    errors = []
    rows = [row for row in catalog["units"] if row["id"] == "protected-control"]
    expected = dict(
        workload_ids=["protected-control"],
        chart_id="chart:aep",
        phase=9,
        needs=["configuration-import"],
        optional_needs=[],
        namespace_role="control",
        kind="operation",
        owner="deployment",
        uninstall="retain",
        multiplicity="operation",
        postconditions=["protected-control-ready", "no-activation"],
        release_profile="lifecycle",
        shared_namespace_refs=[],
        shared_resource_gvks=[],
    )
    if (
        len(rows) != 1
        or any(rows[0].get(key) != value for key, value in expected.items())
        or [row["id"] for row in catalog["units"] if "protected-control" in row["workload_ids"]]
        != ["protected-control"]
        or "protected-control" in catalog["excluded_workload_ids"]
    ):
        errors.append("DEP_PROTECTED_CONTROL")
    dependencies = [
        row
        for row in catalog["required_artifact_dependencies"]
        if row["catalog_id"] == "image:aep-backend"
    ]
    if (
        len(dependencies) != 1
        or dependencies[0]["requires"].count("tool:aep-installer-toolchain") != 1
    ):
        errors.append("DEP_PROTECTED_CONTROL_TOOLCHAIN")
    units = {row["id"]: row for row in catalog["units"]}
    pending, seen = ["configuration-import"], set()
    while pending:
        key = pending.pop()
        if key in {"activation", "verification", "protected-control"} or key not in units:
            errors.append("DEP_PROTECTED_CONTROL_DEPENDENCY")
            break
        if key not in seen:
            seen.add(key)
            pending.extend(units[key]["needs"] + units[key]["optional_needs"])
    return sorted(set(errors))


def protected_control_plan_errors(plan, manifest):
    """Selected step/image joins, without authenticating the supplied metadata."""
    controls = [row for row in plan["steps"] if row["unit_id"] == "protected-control"]
    imports = [row for row in plan["steps"] if row["unit_id"] == "configuration-import"]
    if len(controls) != 1 or len(imports) != 1:
        return ["DEP_PROTECTED_CONTROL_PLAN"]
    step = controls[0]
    releases = [
        row for row in plan["releases"] if row["release_instance_id"] == step["release_instance_id"]
    ]
    if (
        len(releases) != 1
        or step["needs"] != [imports[0]["step_id"]]
        or step["workload_ids"] != ["protected-control"]
        or step["phase"] != 9
        or releases[0]["delivery_owner"] != "helm"
    ):
        return ["DEP_PROTECTED_CONTROL_PLAN"]
    if manifest is None:
        return ["DEP_PROTECTED_CONTROL_PLAN"]
    key = releases[0]["artifact_bindings"].get("image:aep-backend")
    images = [row for row in manifest["artifacts"] if row["artifact_id"] == key]
    if len(images) != 1 or any(
        images[0].get(field) != value
        for field, value in dict(
            catalog_id="image:aep-backend",
            kind="image",
            origin="first_party",
            transport="oci",
            digest_kind="oci_manifest",
            platforms=["linux/amd64"],
        ).items()
    ):
        return ["DEP_PROTECTED_CONTROL_PLAN"]
    return []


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


RELEASE_FIELDS = frozenset(
    {
        "release_instance_id",
        "chart_id",
        "profile",
        "cluster_binding",
        "namespace",
        "release_name",
        "owner_id",
        "delivery_owner",
        "delivery_owner_ref",
        "mode",
        "ownership_evidence_ref",
        "source",
        "values_digest",
        "delivery_needs",
        "site_binding_id",
        "operation_id",
        "attempt_id",
        "artifact_bindings",
    }
)
RETAINED_OWNER_FIELDS = frozenset(
    {
        "owner_instance_id",
        "owner_id",
        "cluster_binding",
        "custody_kind",
        "resource_keys",
    }
)
OPERATOR_CHARTS = {
    "chart:cloudnative-pg": "cnpg",
    "chart:barman-cloud": "barman",
    "chart:cert-manager": "certificates",
    "chart:strimzi-kafka-operator": "kafka-operator",
}
OBSERVED_OWNER_FIELDS = (
    "owner_instance_id",
    "owner_deployment_id",
    "owner_id",
    "owner_release_name",
    "owner_release_namespace",
    "owner_kind",
    "delivery_owner",
    "delivery_owner_ref",
)


def normalize_owned_resources(
    *, profile, deployment_id, releases, retained_owners, rendered, cluster_owners, observations
):
    """Normalize exact release/retained custody; this grants no apply authority.

    Release namespace is Helm storage/delivery identity. A central release may
    own namespaced resources in the five explicit trust zones, while Namespaces
    and bootstrap custody remain outside ordinary product release ownership.
    """
    try:
        return _normalize(
            profile,
            deployment_id,
            releases,
            retained_owners,
            rendered,
            cluster_owners,
            observations,
        )
    except (KeyError, TypeError, IndexError):
        raise ValueError("schema") from None


def _normalize(
    profile, deployment_id, releases, retained_owners, rendered, cluster_owners, observations
):
    spec = _record(_record(profile)["spec"])
    metadata = _record(profile["metadata"])
    if _text(deployment_id) != _text(metadata["name"]):
        raise ValueError("resource_ownership")
    deployment_owner = _text(metadata["owner"])
    cluster = _text(spec["cluster_binding"])
    namespaces = _record(spec["namespace_bindings"])
    if set(namespaces) != {"control", "integrations", "data", "temporal", "observability"}:
        raise ValueError("resource_scope")
    static_namespaces = {_text(name, maximum=63) for name in namespaces.values()}
    if len(static_namespaces) != 5 or any(
        not fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", name) for name in static_namespaces
    ):
        raise ValueError("resource_scope")
    dynamic_prefix = _text(_record(spec["project_execution"])["namespace_prefix"])
    if (
        not fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", dynamic_prefix)
        or len(dynamic_prefix) > 63
        or any(
            name == dynamic_prefix or name.startswith(dynamic_prefix + "-")
            for name in static_namespaces
        )
    ):
        raise ValueError("resource_scope")
    installation = _record(spec["installation"])
    operators = _index(installation["operators"], "unit_id")
    sites = _index(installation["kubernetes_sites"], "site_binding_id")
    if set(operators) - OPERATOR_UNITS:
        raise ValueError("resource_ownership")
    _bounded_render((releases, retained_owners))
    owners = {}
    central = 0
    coordinates = set()
    for key, release in _index(releases, "release_instance_id").items():
        _record(release, RELEASE_FIELDS)
        for name in (
            "chart_id",
            "cluster_binding",
            "namespace",
            "release_name",
            "owner_id",
            "delivery_owner_ref",
        ):
            _text(release[name])
        if release["delivery_owner"] not in {"helm", "flux"} or release["mode"] not in {
            "install",
            "reuse",
        }:
            raise ValueError("schema")
        profile_name = release["profile"]
        if profile_name not in {"central", "connector", "lifecycle", "upstream"}:
            raise ValueError("schema")
        if (profile_name == "upstream") == (release["chart_id"] == "chart:aep"):
            raise ValueError("resource_ownership")
        coordinate = tuple(
            release[name] for name in ("cluster_binding", "namespace", "release_name")
        )
        if coordinate in coordinates:
            raise ValueError("resource_identity")
        coordinates.add(coordinate)
        if release["cluster_binding"] == cluster and (
            release["namespace"] == dynamic_prefix
            or release["namespace"].startswith(dynamic_prefix + "-")
        ):
            raise ValueError("resource_scope")
        operator = OPERATOR_CHARTS.get(release["chart_id"]) if profile_name == "upstream" else None
        if profile_name == "connector":
            site = sites.get(release["site_binding_id"])
            if site is None or any(
                release[name] != site[name]
                for name in ("cluster_binding", "namespace", "release_name")
            ):
                raise ValueError("resource_scope")
            allowed = {release["namespace"]}
        elif release["site_binding_id"] is not None or release["cluster_binding"] != cluster:
            raise ValueError("resource_scope")
        elif operator:
            binding = operators.get(operator)
            if binding is None or any(
                release[name] != binding[name]
                for name in ("mode", "namespace", "release_name", "owner_id")
            ):
                raise ValueError("resource_ownership")
            allowed = {release["namespace"]}
            if not set(binding["watch_namespace_refs"]) <= namespaces.keys():
                raise ValueError("resource_scope")
            allowed |= {namespaces[ref] for ref in binding["watch_namespace_refs"]}
        elif profile_name in {"central", "lifecycle"}:
            if release["namespace"] != namespaces["control"]:
                raise ValueError("resource_scope")
            allowed = static_namespaces
            central += profile_name == "central"
        elif release["namespace"] in static_namespaces:
            allowed = {release["namespace"]}
        else:
            raise ValueError("resource_scope")
        if not operator and (
            release["owner_id"] != deployment_owner or release["mode"] != "install"
        ):
            raise ValueError("resource_ownership")
        if (release["mode"] == "reuse") != (release["ownership_evidence_ref"] is not None):
            raise ValueError("resource_ownership")
        owners[key] = dict(
            instance_id=key,
            kind="release",
            owner_id=release["owner_id"],
            cluster_binding=release["cluster_binding"],
            namespace=release["namespace"],
            release_name=release["release_name"],
            delivery_owner=release["delivery_owner"],
            delivery_owner_ref=release["delivery_owner_ref"],
            allowed_namespaces=allowed,
            operator=operator,
            exact_keys=None,
        )
    if central > 1:
        raise ValueError("resource_ownership")
    for key, retained in _index(retained_owners, "owner_instance_id").items():
        _record(retained, RETAINED_OWNER_FIELDS)
        if key in owners or retained["custody_kind"] not in {"platform", "installation-lifecycle"}:
            raise ValueError("resource_ownership")
        if _text(retained["cluster_binding"]) != cluster:
            raise ValueError("resource_scope")
        owner_id = _text(retained["owner_id"])
        if retained["custody_kind"] == "installation-lifecycle" and owner_id != deployment_owner:
            raise ValueError("resource_ownership")
        keys = [_key(_record(row, RESOURCE_FIELDS)) for row in _rows(retained["resource_keys"])]
        if not keys or len(keys) != len(set(keys)) or any(row[0] != cluster for row in keys):
            raise ValueError("resource_ownership")
        allowed = static_namespaces | {binding["namespace"] for binding in operators.values()}
        for resource in keys:
            name = resource[4] if resource[1:3] == ("", "Namespace") else resource[3]
            if name and (
                name not in allowed
                or name == dynamic_prefix
                or name.startswith(dynamic_prefix + "-")
            ):
                raise ValueError("resource_scope")
        owners[key] = dict(
            instance_id=key,
            kind="retained",
            owner_id=owner_id,
            cluster_binding=cluster,
            namespace="",
            release_name="",
            delivery_owner=None,
            delivery_owner_ref=None,
            allowed_namespaces=allowed,
            operator=None,
            exact_keys=set(keys),
        )
    grants = _record(cluster_owners)
    for key, owner_id in grants.items():
        if not isinstance(key, tuple) or len(key) != len(RESOURCE_FIELDS):
            raise ValueError("schema")
        _key(dict(zip(RESOURCE_FIELDS, key, strict=True)))
        owner = owners[_text(owner_id)]
        if key[3] or key[0] != owner["cluster_binding"]:
            raise ValueError("resource_ownership")
        if owner["kind"] == "retained":
            if key not in owner["exact_keys"]:
                raise ValueError("resource_ownership")
        elif not owner["operator"]:
            raise ValueError("resource_ownership")
        if key[1:3] == ("", "Namespace") and key[4] not in owner["allowed_namespaces"]:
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
        owner = owners[owner_id]
        api_version, kind = _text(obj["apiVersion"]), _text(obj["kind"])
        if api_version == "v1" and kind == "List":
            for item in _rows(obj["items"]):
                add(item, owner_id)
            return
        parts = api_version.split("/")
        if len(parts) not in (1, 2) or not all(parts):
            raise ValueError("schema")
        group, version = ("", parts[0]) if len(parts) == 1 else parts
        meta = _record(obj["metadata"])
        key = _key(
            dict(
                cluster_binding=owner["cluster_binding"],
                api_group=group,
                kind=kind,
                namespace=meta.get("namespace", ""),
                name=meta["name"],
            )
        )
        scope = scopes.get((group, version, kind))
        if owner["kind"] == "retained" and key not in owner["exact_keys"]:
            raise ValueError("resource_ownership")
        if scope == "Namespaced":
            if not key[3] or key[3] not in owner["allowed_namespaces"]:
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
        add(row["object"], _text(row["owner_instance_id"]))
    if observations is not None:
        observations = _record(
            observations,
            {"cluster_binding", "observed_resources", "api_capabilities", "schema_digests"},
        )
        target = _text(observations["cluster_binding"])
        if any(key[0] != target for key in resources):
            raise ValueError("resource_scope")
        for field in ("api_capabilities", "schema_digests"):
            _bounded_render(_rows(observations[field]))
        observed_keys = set()
        _bounded_render(_rows(observations["observed_resources"]))
        for row in _rows(observations["observed_resources"]):
            _record(row, {*RESOURCE_FIELDS, *OBSERVED_OWNER_FIELDS, "resource_uid"})
            key = _key(row)
            _text(row["resource_uid"])
            for field in OBSERVED_OWNER_FIELDS[:5]:
                _text(row[field], empty=field in {"owner_release_name", "owner_release_namespace"})
            if row["owner_kind"] == "release":
                if row["delivery_owner"] not in {"helm", "flux"}:
                    raise ValueError("resource_ownership")
                _text(row["delivery_owner_ref"])
            elif row["owner_kind"] != "retained" or (
                row["delivery_owner"] is not None or row["delivery_owner_ref"] is not None
            ):
                raise ValueError("resource_ownership")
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
                    owner["kind"],
                    owner["delivery_owner"],
                    owner["delivery_owner_ref"],
                )
                if tuple(row[field] for field in OBSERVED_OWNER_FIELDS) != expected:
                    raise ValueError("resource_ownership")
    return tuple(
        MappingProxyType(
            {
                **dict(zip(RESOURCE_FIELDS, key, strict=True)),
                "owner_instance_id": resources[key],
                "owner_kind": owners[resources[key]]["kind"],
            }
        )
        for key in sorted(resources)
    )


def normalize_installation_resources(
    *, profile, plan, catalog, rendered, cluster_owners, observations=None
):
    """Join attributed render objects to logical placement and independent custody.

    Attribution is structural input, not trusted chart provenance. The rendering
    owner must bind these bytes to the selected chart and values before applying.
    This pure function grants no delivery or runtime authority.
    """
    try:
        _record(rendered, {"objects", "kind_scopes"})
        _bounded_render(rendered["objects"])
        owners = {row["release_instance_id"]: row for row in _rows(plan["releases"])} | {
            row["owner_instance_id"]: row for row in _rows(plan["retained_owners"])
        }
        plain_rows, attributed = [], {}
        for row in _rows(rendered["objects"]):
            _record(row, {"owner_instance_id", "placement_step_id", "object"})
            owner_id, step_id = _text(row["owner_instance_id"]), _text(row["placement_step_id"])
            owner = owners[owner_id]
            plain_rows.append(dict(owner_instance_id=owner_id, object=row["object"]))
            pending = [row["object"]]
            while pending:
                obj = _record(pending.pop())
                if obj["apiVersion"] == "v1" and obj["kind"] == "List":
                    pending.extend(_rows(obj["items"]))
                    continue
                version = _text(obj["apiVersion"])
                parts = version.split("/")
                group = "" if len(parts) == 1 else parts[0]
                meta = _record(obj["metadata"])
                key = _key(
                    dict(
                        cluster_binding=owner["cluster_binding"],
                        api_group=group,
                        kind=obj["kind"],
                        namespace=meta.get("namespace", ""),
                        name=meta["name"],
                    )
                )
                if key in attributed:
                    raise ValueError("resource_identity")
                attributed[key] = dict(api_version=version, placement_step_id=step_id)
        normalized = normalize_owned_resources(
            profile=profile,
            deployment_id=plan["deployment_id"],
            releases=plan["releases"],
            retained_owners=plan["retained_owners"],
            rendered=dict(objects=tuple(plain_rows), kind_scopes=rendered["kind_scopes"]),
            cluster_owners=cluster_owners,
            observations=observations,
        )
        result = tuple(
            MappingProxyType(dict(row, **attributed[resource_key(row)])) for row in normalized
        )
        errors = _plan_resource_errors(
            dict(plan, rendered_resources=result),
            catalog,
            dict(
                namespace_bindings=profile["spec"]["namespace_bindings"],
                installation=profile["spec"]["installation"],
            ),
            (),
        )
        if errors:
            raise ValueError(
                "resource_scope" if "DEP_RESOURCE_NAMESPACE" in errors else "resource_placement"
            )
        return result
    except (KeyError, TypeError, IndexError):
        raise ValueError("schema") from None


def _installation_unique(rows, field, code):
    result = {row[field]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError(code)
    return result


def _installation_worker_union(candidate, retained):
    result = {}
    for values in (candidate, retained):
        if type(values) is not list or len(values) > 500:
            raise ValueError("installation_worker_builds")
        seen = set()
        for row in values:
            _record(
                row,
                {
                    "build_id",
                    "release_manifest_digest",
                    "configuration_digest",
                    "image_artifact_id",
                },
            )
            _text(row["build_id"])
            _text(row["image_artifact_id"])
            if any(
                not fullmatch(r"[a-f0-9]{64}", _text(row[key]))
                for key in ("release_manifest_digest", "configuration_digest")
            ):
                raise ValueError("installation_worker_builds")
            key = row["build_id"]
            if key in seen or key in result and result[key] != row:
                raise ValueError("installation_worker_builds")
            seen.add(key)
            result[key] = row
    return result


def _installation_event_order(graph):
    pending = {key: set(value) for key, value in graph.items()}
    if any(not dependencies <= pending.keys() for dependencies in pending.values()):
        raise ValueError("installation_dependency")
    order = []
    while pending:
        ready = sorted(key for key, dependencies in pending.items() if not dependencies)
        if not ready:
            raise ValueError("installation_cycle")
        for key in ready:
            order.append(key)
            del pending[key]
        for dependencies in pending.values():
            dependencies.difference_update(ready)
    return tuple(order)


def installation_order(
    *, plan, candidate_worker_builds, retained_worker_builds, expected_release_owners
):
    """Pure graph predicates over closed validated JSON; no IO or effect authority."""
    candidate = candidate_worker_builds
    retained = retained_worker_builds
    expected = expected_release_owners
    releases = _installation_unique(
        plan["releases"], "release_instance_id", "installation_release_identity"
    )
    steps = _installation_unique(plan["steps"], "step_id", "installation_step_identity")
    builds = _installation_unique(plan["worker_builds"], "build_id", "installation_worker_builds")
    if builds != _installation_worker_union(candidate, retained):
        raise ValueError("installation_worker_builds")
    central = [row for row in releases.values() if row["profile"] == "central"]
    if len(central) != 1:
        raise ValueError("installation_central_release")
    central = central[0]
    if central["cluster_binding"] != plan["cluster_binding"]:
        raise ValueError("installation_central_release")
    if type(expected) is not dict or expected.keys() != releases.keys():
        raise ValueError("installation_delivery_owner")
    coordinates, operations, sites = set(), set(), set()
    graph = {}
    for key, release in releases.items():
        coordinate = tuple(
            release[name] for name in ("cluster_binding", "namespace", "release_name")
        )
        if coordinate in coordinates:
            raise ValueError("installation_release_collision")
        coordinates.add(coordinate)
        owner = {
            name: release[name]
            for name in (
                "cluster_binding",
                "namespace",
                "release_name",
                "delivery_owner",
                "delivery_owner_ref",
            )
        }
        if expected[key] != owner:
            raise ValueError("installation_delivery_owner")
        profile = release["profile"]
        if profile == "upstream":
            if release["chart_id"] == "chart:aep" or release["chart_id"].startswith("chart:aep-"):
                raise ValueError("installation_chart_profile")
        elif (
            release["chart_id"] != "chart:aep"
            or release["source"] != central["source"]
            or release["owner_id"] != plan["owner_id"]
            or release["mode"] != "install"
        ):
            raise ValueError("installation_chart_profile")
        if (release["mode"] == "reuse") != (release["ownership_evidence_ref"] is not None):
            raise ValueError("installation_reuse")
        operation = (release["operation_id"], release["attempt_id"])
        site = release["site_binding_id"]
        if profile == "lifecycle":
            if None in operation or site is not None or operation in operations:
                raise ValueError("installation_operation_identity")
            operations.add(operation)
        elif operation != (None, None):
            raise ValueError("installation_operation_identity")
        if profile == "connector":
            if site is None or site in sites:
                raise ValueError("installation_site_identity")
            sites.add(site)
        elif site is not None:
            raise ValueError("installation_site_identity")
        dependencies = set()
        for dependency in release["delivery_needs"]:
            if dependency["kind"] == "objects_delivered":
                dependencies.add(("delivery", dependency["release_instance_id"]))
            else:
                step = steps.get(dependency["step_id"])
                if step is None or dependency["postcondition_id"] not in step["postcondition_ids"]:
                    raise ValueError("installation_postcondition")
                dependencies.add(("step", dependency["step_id"]))
        graph[("delivery", key)] = dependencies
    used_releases, worker_ids = set(), set()
    operation_steps = set()
    for key, step in steps.items():
        dependencies = set()
        for need in step["needs"]:
            if need not in steps or steps[need]["phase"] > step["phase"]:
                raise ValueError("installation_step_dependency")
            dependencies.add(("step", need))
        release_key = step["release_instance_id"]
        release = releases.get(release_key)
        if release_key is not None:
            if release is None:
                raise ValueError("installation_release_reference")
            used_releases.add(release_key)
            dependencies.add(("delivery", release_key))
            if step["site_binding_id"] != release["site_binding_id"] or (
                step["operation_id"],
                step["attempt_id"],
            ) != (release["operation_id"], release["attempt_id"]):
                raise ValueError("installation_step_binding")
            if release["profile"] == "lifecycle":
                if release_key in operation_steps:
                    raise ValueError("installation_operation_identity")
                operation_steps.add(release_key)
        elif any(
            step[name] is not None
            for name in ("site_binding_id", "operation_id", "attempt_id", "build_id")
        ):
            raise ValueError("installation_step_binding")
        if step["build_id"] is not None:
            if (
                step["unit_id"] != "workers"
                or release != central
                or step["build_id"] not in builds
                or step["build_id"] in worker_ids
            ):
                raise ValueError("installation_worker_builds")
            worker_ids.add(step["build_id"])
        elif step["unit_id"] == "workers":
            raise ValueError("installation_worker_builds")
        if not set(step["workload_ids"]) <= set(plan["enabled_workload_ids"]):
            raise ValueError("installation_workloads")
        graph[("step", key)] = dependencies
    if used_releases != releases.keys() or worker_ids != builds.keys():
        raise ValueError("installation_incomplete")
    return _installation_event_order(graph)


def delivery_prerequisites(releases, steps):
    by_unit = {}
    for step in steps:
        by_unit.setdefault(step["unit_id"], []).append(step)
    if not {"installation-reservation", "delivery-bootstrap"} <= by_unit.keys():
        raise ValueError("graph_delivery_prerequisite")
    for key, release in releases.items():
        owned = [step for step in steps if step["release_instance_id"] == key]
        if release["profile"] == "central":
            required = {row["step_id"] for row in by_unit["installation-reservation"]}
        elif any(step["unit_id"] == "installation-reservation" for step in owned):
            required = {row["step_id"] for row in by_unit["delivery-bootstrap"]}
        else:
            required = {need for step in owned for need in step["needs"]}
        observed_dependencies = {
            row["step_id"] for row in release["delivery_needs"] if row["kind"] == "postcondition"
        }
        if not required <= observed_dependencies:
            raise ValueError("graph_delivery_prerequisite")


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
    errors = protected_control_packaging_errors(packaging) + protected_control_deployment_errors(
        catalog
    )
    errors += protected_control_plan_errors(plan, manifests.get(plan["release_manifest_digest"]))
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
    steps = {row["step_id"]: row for row in plan["steps"]}
    releases = {row["release_instance_id"]: row for row in plan["releases"]}
    builds = {row["build_id"]: row for row in plan["worker_builds"]}
    if len(steps) != len(plan["steps"]):
        errors.append("DEP_STEP_DUPLICATE")
    unit_counts = Counter(row["unit_id"] for row in steps.values())
    if set(unit_counts) != active_units:
        errors.append("DEP_UNIT_SELECTION")
    previous = plan["upgrade_from"]
    retained = previous["retained_worker_builds"] if previous else []
    expected_retained = {row["build_id"]: row for row in retained}
    candidate = [
        row
        for row in builds.values()
        if row["release_manifest_digest"] == plan["release_manifest_digest"]
        and row["build_id"] not in expected_retained
    ]
    if not candidate:
        errors.append("DEP_CURRENT_WORKER_MISSING")
    if previous and (
        len(expected_retained) != len(retained)
        or {row["release_manifest_digest"] for row in retained}
        != set(previous["active_build_manifest_digests"])
    ):
        errors.append("DEP_RETAINED_INVENTORY")
    if not expected_retained.keys() <= builds.keys():
        errors.append("DEP_RETAINED_WORKER_MISSING")
    if builds.keys() - {row["build_id"] for row in candidate} != expected_retained.keys():
        errors.append("DEP_RETAINED_INVENTORY")
    for key, row in expected_retained.items():
        if builds.get(key) != row:
            errors.append("DEP_RETAINED_IDENTITY")
    for row in builds.values():
        manifest = manifests.get(row["release_manifest_digest"])
        if manifest is None:
            errors.append("DEP_MANIFEST_MISSING")
            continue
        if row in candidate and row["configuration_digest"] != plan["configuration_digest"]:
            errors.append("DEP_WORKER_CONFIGURATION")
        image = next(
            (a for a in manifest["artifacts"] if a["artifact_id"] == row["image_artifact_id"]),
            None,
        )
        if image is None or (image["catalog_id"], image["kind"], image["origin"]) != (
            "image:aep-backend",
            "image",
            "first_party",
        ):
            errors.append("DEP_WORKER_IMAGE")
    sites = {row["site_binding_id"]: row for row in settings["kubernetes_sites"]}
    site_steps = [row for row in steps.values() if row["unit_id"] == "site-connector"]
    if len(sites) != len(settings["kubernetes_sites"]) or Counter(
        row["site_binding_id"] for row in site_steps
    ) != Counter({key: 1 for key in sites}):
        errors.append("DEP_SITE_BINDING")
    errors += graph_errors({key: set(row["needs"]) for key, row in steps.items()}, "DEP_PLAN")
    for step in steps.values():
        unit = recipes.get(step["unit_id"])
        if unit is None:
            continue
        if unit["multiplicity"] == "single" and unit_counts[unit["id"]] != 1:
            errors.append("DEP_MULTIPLICITY")
        required_units = set(unit["needs"]) | (set(unit["optional_needs"]) & active_units)
        required_steps = {key for key, other in steps.items() if other["unit_id"] in required_units}
        if not required_steps <= set(step["needs"]):
            errors.append("DEP_PREREQUISITE_MISSING")
        if not set(unit["postconditions"]) <= set(step["postcondition_ids"]):
            errors.append("DEP_POSTCONDITION_MISSING")
        if step["phase"] != unit["phase"] or set(step["workload_ids"]) != (
            set(unit["workload_ids"]) & enabled
        ):
            errors.append("DEP_STEP_RECIPE")
        release = releases.get(step["release_instance_id"])
        if unit["release_profile"] is None:
            if step["release_instance_id"] is not None:
                errors.append("DEP_STEP_RELEASE")
        elif release is None or (release["profile"], release["chart_id"]) != (
            unit["release_profile"],
            unit["chart_id"],
        ):
            errors.append("DEP_STEP_RELEASE")
        if (unit["id"] == "workers") != (step["build_id"] is not None):
            errors.append("DEP_WORKER_BUILD_ID")
    graph_codes = {
        "installation_release_identity": "DEP_RELEASE_DUPLICATE",
        "installation_step_identity": "DEP_STEP_DUPLICATE",
        "installation_worker_builds": "DEP_WORKER_INVENTORY",
        "installation_central_release": "DEP_CENTRAL_RELEASE",
        "installation_delivery_owner": "DEP_DELIVERY_OWNER",
        "installation_release_collision": "DEP_RELEASE_COLLISION",
        "installation_chart_profile": "DEP_CHART_PROFILE",
        "installation_reuse": "DEP_REUSE_OWNERSHIP",
        "installation_operation_identity": "DEP_OPERATION_IDENTITY",
        "installation_site_identity": "DEP_SITE_BINDING",
        "installation_postcondition": "DEP_DELIVERY_POSTCONDITION",
        "installation_step_dependency": "DEP_STEP_DEPENDENCY",
        "installation_release_reference": "DEP_STEP_RELEASE",
        "installation_step_binding": "DEP_STEP_BINDING",
        "installation_workloads": "DEP_STEP_RECIPE",
        "installation_incomplete": "DEP_PLAN_INCOMPLETE",
        "installation_dependency": "DEP_PLAN_MISSING",
        "installation_cycle": "DEP_PLAN_CYCLE",
    }
    try:
        installation_order(
            plan=plan,
            candidate_worker_builds=candidate,
            retained_worker_builds=retained,
            expected_release_owners=selection["release_owners"],
        )
    except ValueError as exc:
        errors.append(graph_codes.get(str(exc), "DEP_INSTALLATION_GRAPH"))
    try:
        delivery_prerequisites(releases, list(steps.values()))
    except ValueError:
        errors.append("DEP_DELIVERY_PREREQUISITE")
    for release in releases.values():
        owned = [
            row
            for row in steps.values()
            if row["release_instance_id"] == release["release_instance_id"]
        ]
        if not owned:
            continue
        unit = recipes.get(owned[0]["unit_id"])
        if unit is None:
            continue
        if release["profile"] == "connector":
            site = sites.get(release["site_binding_id"])
            if site is None or any(
                release[key] != site[key]
                for key in ("cluster_binding", "namespace", "release_name")
            ):
                errors.append("DEP_SITE_BINDING")
        elif release["cluster_binding"] != plan["cluster_binding"]:
            errors.append("DEP_CLUSTER_IDENTITY")
        if unit["owner"] == "platform":
            binding = operators.get(unit["id"])
            if binding is None or any(
                release[key] != binding[key]
                for key in ("mode", "namespace", "release_name", "owner_id")
            ):
                errors.append("DEP_OPERATOR_BINDING")
        elif release["profile"] != "connector":
            expected_namespace = (
                namespaces["control"]
                if release["profile"] in {"central", "lifecycle"}
                else namespaces.get(unit["namespace_role"])
            )
            if release["namespace"] != expected_namespace:
                errors.append("DEP_NAMESPACE_BINDING")
        if release["mode"] == "reuse" and (
            unit["owner"] != "platform" or not release["ownership_evidence_ref"]
        ):
            errors.append("DEP_REUSE_OWNERSHIP")
        for key, code in (("namespace", "DEP_NAMESPACE"), ("release_name", "DEP_RELEASE_NAME")):
            if not fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", release[key]):
                errors.append(code)
        if target is None:
            continue
        artifacts = {row["artifact_id"]: row for row in target["artifacts"]}
        required = {
            family
            for step in owned
            for workload in step["workload_ids"]
            if workload in workloads
            for family in workloads[workload]["artifact_ids"]
        } | {release["chart_id"]}
        bindings = release["artifact_bindings"]
        if set(bindings) != required:
            errors.append("DEP_ARTIFACT_BINDING_SET")
        source = release["source"]
        source_artifact = artifacts.get(source["artifact_id"])
        if (
            (
                source["artifact_id"] != bindings.get(release["chart_id"])
                or source_artifact is None
                or source_artifact["kind"] != "chart"
            )
            or source["kind"] == "git"
            and (
                source_artifact.get("chart_source")
                != {key: source[key] for key in ("repository_binding_id", "commit", "chart_path")}
                or source_artifact["source_commit"] != source["commit"]
            )
        ):
            errors.append("DEP_CHART_SOURCE")
        for family, artifact_id in bindings.items():
            artifact = artifacts.get(artifact_id)
            if artifact is None or artifact["catalog_id"] != family:
                errors.append("DEP_EXACT_ARTIFACT_BINDING")
                continue
            closure, pending = set(), list(artifact["dependencies"])
            while pending:
                dependency = pending.pop()
                if dependency in closure:
                    continue
                closure.add(dependency)
                if dependency in artifacts:
                    pending.extend(artifacts[dependency]["dependencies"])
            found = {artifacts[key]["catalog_id"] for key in closure if key in artifacts}
            expected = {
                key
                for row in catalog["required_artifact_dependencies"]
                if row["catalog_id"] == family
                for key in row["requires"]
            }
            if not expected <= found or not closure <= artifacts.keys():
                errors.append("DEP_BUILD_CLOSURE")
    operator_releases = {
        steps[step_id]["unit_id"]: releases.get(steps[step_id]["release_instance_id"])
        for step_id in steps
        if steps[step_id]["unit_id"] in {"cnpg", "barman"}
    }
    if all(operator_releases.get(key) for key in ("cnpg", "barman")) and (
        operator_releases["cnpg"]["namespace"] != operator_releases["barman"]["namespace"]
    ):
        errors.append("DEP_BARMAN_NAMESPACE")
    errors += _plan_resource_errors(plan, catalog, selection, observed_resources)
    return sorted(set(errors))


def resource_sharing_errors(catalog):
    """Closed cross-zone placement grants, independent of release custody."""
    zones = {"control", "integrations", "data", "temporal", "observability"}
    permitted = {
        "foundation": {
            ("", "v1", "ResourceQuota"),
            ("", "v1", "LimitRange"),
            ("networking.k8s.io", "v1", "NetworkPolicy"),
        },
        "credentials": {("", "v1", "Secret")},
    }
    try:
        for unit in catalog["units"]:
            refs, rows = unit["shared_namespace_refs"], unit["shared_resource_gvks"]
            if not isinstance(refs, (list, tuple)) or not isinstance(rows, (list, tuple)):
                return ["DEP_RESOURCE_SHARING"]
            keys = [tuple(row[key] for key in ("api_group", "version", "kind")) for row in rows]
            if (
                bool(refs) != bool(rows)
                or len(refs) != len(set(refs))
                or not set(refs) <= zones
                or len(keys) != len(set(keys))
                or any(set(row) != {"api_group", "version", "kind"} for row in rows)
                or not set(keys) <= permitted.get(unit["id"], set())
            ):
                return ["DEP_RESOURCE_SHARING"]
    except (KeyError, TypeError):
        return ["DEP_RESOURCE_SHARING"]
    return []


def _plan_resource_errors(plan, catalog, selection, observed_resources):
    errors = []
    releases = {row["release_instance_id"]: row for row in plan["releases"]}
    retained = {row["owner_instance_id"]: row for row in plan["retained_owners"]}
    if len(retained) != len(plan["retained_owners"]) or retained.keys() & releases.keys():
        errors.append("DEP_RESOURCE_OWNER")
    observed = {resource_key(row): row for row in observed_resources}
    if len(observed) != len(observed_resources):
        errors.append("DEP_OBSERVED_IDENTITY_AMBIGUOUS")
    keys = set()
    namespaces = selection["namespace_bindings"]
    steps = {row["step_id"]: row for row in plan["steps"]}
    recipes = {row["id"]: row for row in catalog["units"]}
    if (
        len(steps) != len(plan["steps"])
        or len(recipes) != len(catalog["units"])
        or len(releases) != len(plan["releases"])
    ):
        return [*errors, "DEP_RESOURCE_PLACEMENT"]
    sharing = resource_sharing_errors(catalog)
    if sharing:
        return [*errors, *sharing]
    operators = {row["unit_id"]: row for row in selection["installation"]["operators"]}
    sites = {row["site_binding_id"]: row for row in selection["installation"]["kubernetes_sites"]}
    for resource in plan["rendered_resources"]:
        key = resource_key(resource)
        if key in keys:
            errors.append("DEP_RESOURCE_COLLISION")
        keys.add(key)
        kind = resource["owner_kind"]
        owner = (releases if kind == "release" else retained).get(resource["owner_instance_id"])
        if owner is None or kind == "release" and owner["mode"] != "install":
            errors.append("DEP_RESOURCE_OWNER")
            continue
        if owner["cluster_binding"] != resource["cluster_binding"]:
            errors.append("DEP_RESOURCE_CLUSTER")
        step = steps.get(resource["placement_step_id"])
        recipe = recipes.get(step["unit_id"]) if step else None
        if (
            recipe is None
            or (kind == "release" and step["release_instance_id"] != resource["owner_instance_id"])
            or (
                kind == "retained"
                and step["release_instance_id"] is not None
                and recipe["id"] != "installation-reservation"
            )
        ):
            errors.append("DEP_RESOURCE_PLACEMENT")
        else:
            allowed = {namespaces.get(recipe["namespace_role"])}
            if recipe["id"] == "bootstrap-pull-credentials":
                allowed = {row["namespace"] for row in operators.values()}
            elif recipe["owner"] == "platform":
                binding = operators.get(recipe["id"], {})
                allowed = {binding.get("namespace")} | {
                    namespaces[ref]
                    for ref in binding.get("watch_namespace_refs", [])
                    if ref in namespaces
                }
            elif recipe["id"] == "site-connector":
                allowed = {sites.get(step["site_binding_id"], {}).get("namespace")}
            version = resource["api_version"].split("/")
            group, version = ("", version[0]) if len(version) == 1 else (version[0], version[-1])
            if group != resource["api_group"] or len(resource["api_version"].split("/")) > 2:
                errors.append("DEP_RESOURCE_PLACEMENT")
            if (
                dict(api_group=group, version=version, kind=resource["kind"])
                in recipe["shared_resource_gvks"]
            ):
                allowed |= {namespaces[ref] for ref in recipe["shared_namespace_refs"]}
            if resource["namespace"] and resource["namespace"] not in allowed:
                errors.append("DEP_RESOURCE_NAMESPACE")
        if kind == "retained":
            if key not in {resource_key(row) for row in owner["resource_keys"]}:
                errors.append("DEP_RESOURCE_OWNER")
            release_namespace, release_name, delivery_owner, delivery_ref = "", "", None, None
        else:
            allowed = (
                set(namespaces.values())
                if owner["profile"] in {"central", "lifecycle"}
                else {owner["namespace"]}
            )
            operator = OPERATOR_CHARTS.get(owner["chart_id"])
            if operator in operators:
                allowed |= {
                    namespaces[ref]
                    for ref in operators[operator]["watch_namespace_refs"]
                    if ref in namespaces
                }
            if resource["namespace"] and resource["namespace"] not in allowed:
                errors.append("DEP_RESOURCE_NAMESPACE")
            if not resource["namespace"] and owner["chart_id"] not in OPERATOR_CHARTS:
                errors.append("DEP_RESOURCE_OWNER")
            release_namespace, release_name = owner["namespace"], owner["release_name"]
            delivery_owner, delivery_ref = owner["delivery_owner"], owner["delivery_owner_ref"]
        if key in observed:
            expected = (
                resource["owner_instance_id"],
                plan["deployment_id"],
                owner["owner_id"],
                release_name,
                release_namespace,
                kind,
                delivery_owner,
                delivery_ref,
            )
            if tuple(observed[key][field] for field in OBSERVED_OWNER_FIELDS) != expected:
                errors.append("DEP_EXISTING_OWNER_COLLISION")
    return errors


def resource_key(resource):
    return tuple(resource[k] for k in ("cluster_binding", "api_group", "kind", "namespace", "name"))
