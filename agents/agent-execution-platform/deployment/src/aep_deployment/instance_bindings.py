"""Bounded candidate recipe inputs, not the installation compiler or a verified plan.

Callers supply bytes, never authentication booleans or forged verifier records.
Digest equality here proves identity only. The eventual compiler must compose
the canonical release verifier before rendering, ownership checks or apply.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite
from pathlib import Path
from types import MappingProxyType

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from aep_deployment.foundation import compile_profile
from aep_deployment.plan import (
    protected_control_deployment_errors,
    protected_control_packaging_errors,
    resource_sharing_errors,
)
from aep_deployment.selection import select_workloads

DATA = Path(__file__).parent / "data"
MAX_NODES = 100_000
MAX_DEPTH = 64


@dataclass(frozen=True)
class DeploymentSelection:
    profile_sha256: str
    configuration_digest: str
    release_manifest_sha256: str
    packaging_catalog_sha256: str
    deployment_catalog_sha256: str
    enabled_workload_ids: tuple[str, ...]
    recipes: tuple[Mapping, ...]
    authenticated: bool = False
    qualified_for_apply: bool = False
    qualified_for_runtime: bool = False


def _bounded_json(value):
    pending = [(value, 0)]
    nodes = 0
    size = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise ValueError("selection_json_limit")
        if type(item) is dict:
            if len(item) > MAX_NODES // 2:
                raise ValueError("selection_json_limit")
            if any(type(key) is not str for key in item):
                raise ValueError("selection_json")
            pending.extend((child, depth + 1) for child in item.values())
            pending.extend((key, depth + 1) for key in item)
        elif type(item) is list:
            if len(item) > MAX_NODES:
                raise ValueError("selection_json_limit")
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is str:
            try:
                size += len(item.encode("utf-8"))
            except UnicodeError:
                raise ValueError("selection_json") from None
        elif not (
            item is None or type(item) in {bool, int} or type(item) is float and isfinite(item)
        ):
            raise ValueError("selection_json")
        if size > 16 * 1024 * 1024 or len(pending) > MAX_NODES:
            raise ValueError("selection_json_limit")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("selection_json")
        result[key] = value
    return result


def _decode(content, limit):
    if type(content) is not bytes or not 0 < len(content) <= limit:
        raise ValueError("selection_bytes")
    try:
        value = json.loads(content.decode("utf-8"), object_pairs_hook=_object)
        _bounded_json(value)
        if type(value) is not dict:
            raise ValueError("selection_json")
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("selection_json") from None
    return value


def _validate(value, schema_name, definition=None):
    schema = json.loads((DATA / f"{schema_name}.schema.json").read_bytes())
    if definition:
        schema = {"$defs": schema["$defs"], "$ref": f"#/$defs/{definition}"}
    try:
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)
    except (ValidationError, ValueError, TypeError, RecursionError):
        raise ValueError("selection_schema") from None


def _index(rows, key):
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError("selection_duplicate")
    return result


def _order(units, graph):
    if any(not dependencies <= graph.keys() for dependencies in graph.values()):
        raise ValueError("selection_prerequisite")
    if any(
        units[dependency]["phase"] > units[key]["phase"]
        for key in graph
        for dependency in graph[key]
    ):
        raise ValueError("selection_phase")
    pending = {key: set(dependencies) for key, dependencies in graph.items()}
    ordered = []
    while pending:
        ready = [key for key, dependencies in pending.items() if not dependencies]
        if not ready:
            raise ValueError("selection_cycle")
        key = min(ready, key=lambda key: (units[key]["phase"], key))
        ordered.append(key)
        del pending[key]
        for dependencies in pending.values():
            dependencies.discard(key)
    return ordered


def _catalogs(packaging, deployment):
    _validate(packaging, "packaging")
    _validate(deployment, "deployment")
    if resource_sharing_errors(deployment):
        raise ValueError("selection_resource_sharing")
    workloads = _index(packaging["workloads"], "id")
    families = _index(packaging["artifacts"], "id")
    units = _index(deployment["units"], "id")
    excluded = set(deployment["excluded_workload_ids"])
    covered = {workload for unit in units.values() for workload in unit["workload_ids"]}
    if covered & excluded or covered | excluded != workloads.keys():
        raise ValueError("selection_coverage")
    if deployment["packaging_catalog"] != "packaging.json":
        raise ValueError("selection_catalog_reference")
    for workload in workloads.values():
        if not set(workload["artifact_ids"]) <= families.keys():
            raise ValueError("selection_catalog_reference")
    for row in deployment["required_artifact_dependencies"]:
        if row["catalog_id"] not in families or not set(row["requires"]) <= families.keys():
            raise ValueError("selection_catalog_reference")
    for unit in units.values():
        if unit["namespace_role"] not in {
            "none",
            "control",
            "data",
            "temporal",
            "integrations",
            "observability",
            "certificate_operator",
            "cnpg_operator",
            "kafka_operator",
            "site",
        }:
            raise ValueError("selection_namespace_role")
        if (
            set(unit["needs"]) & set(unit["optional_needs"])
            or (unit["kind"] in {"release", "component", "connector", "operation"})
            != (unit["chart_id"] is not None)
            or unit["chart_id"] is not None
            and unit["chart_id"] not in families
        ):
            raise ValueError("selection_recipe")
        profile = {
            "release": "upstream",
            "component": "central",
            "connector": "connector",
            "operation": "lifecycle",
        }.get(unit["kind"])
        if (
            unit["release_profile"] != profile
            or (
                profile in {"central", "connector", "lifecycle"} and unit["chart_id"] != "chart:aep"
            )
            or (profile == "upstream" and unit["chart_id"].startswith("chart:aep"))
        ):
            raise ValueError("selection_recipe")
        for workload_id in unit["workload_ids"]:
            workload = workloads[workload_id]
            if workload["chart_id"] is not None and workload["chart_id"] != unit["chart_id"]:
                raise ValueError("selection_chart_owner")
            if (
                workload["kind"] == "Pod"
                and workload["owner"] == "controller"
                and unit["chart_id"] is not None
            ):
                raise ValueError("selection_runtime_owner")
    for workload, owner in (
        ("runner", "runtime-content"),
        ("sandbox", "runtime-content"),
        ("knowledge-read-mcp", "core"),
    ):
        if [unit["id"] for unit in units.values() if workload in unit["workload_ids"]] != [owner]:
            raise ValueError("selection_runtime_owner")
    if any(
        units.get(key, {}).get("namespace_role") != "control"
        for key in ("workers", "runtime-content")
    ):
        raise ValueError("selection_runtime_owner")
    _order(units, {key: set(unit["needs"] + unit["optional_needs"]) for key, unit in units.items()})
    if protected_control_packaging_errors(packaging) or protected_control_deployment_errors(
        deployment
    ):
        raise ValueError("selection_protected_control")
    return workloads, units, excluded


def compile_selection(*, profile, raw_manifest, packaging_catalog_bytes, deployment_catalog_bytes):
    """Return immutable structural selection; no signatures, IO effects or apply."""
    _bounded_json(profile)
    try:
        compiled = compile_profile(profile)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("selection_profile") from None
    # Consume the detached snapshot validated by the foundation compiler.
    spec = json.loads(compiled["canonical_profile"])["spec"]
    manifest = _decode(raw_manifest, 16 * 1024 * 1024)
    packaging = _decode(packaging_catalog_bytes, 1024 * 1024)
    deployment = _decode(deployment_catalog_bytes, 1024 * 1024)
    _validate(manifest, "domain", "ReleaseManifest")
    manifest_digest = sha256(raw_manifest).hexdigest()
    packaging_digest = sha256(packaging_catalog_bytes).hexdigest()
    deployment_digest = sha256(deployment_catalog_bytes).hexdigest()
    if (
        manifest_digest != spec["release_manifest_digest"]
        or packaging_digest != manifest["packaging_catalog_digest"]
        or deployment_digest != manifest["deployment_catalog_digest"]
        or sha256((DATA / "domain.schema.json").read_bytes()).hexdigest()
        != manifest["configuration_schema_digest"]
    ):
        raise ValueError("selection_digest")
    workloads, units, excluded = _catalogs(packaging, deployment)
    chosen = select_workloads(
        profile=profile,
        packaging_catalog=packaging,
        deployment_catalog=deployment,
        selected_workload_ids=manifest["selected_workload_ids"],
    )
    enabled = set(chosen.enabled_workload_ids)
    active = {key: units[key] for key in chosen.enabled_unit_ids}
    graph = {
        key: set(unit["needs"]) | (set(unit["optional_needs"]) & active.keys())
        for key, unit in active.items()
    }
    recipes = []
    for key in _order(units, graph):
        recipe = {
            name: tuple(value) if isinstance(value, list) else value
            for name, value in active[key].items()
            if name != "optional_needs"
        }
        recipe["needs"] = tuple(sorted(graph[key]))
        recipe["workload_ids"] = tuple(sorted(enabled & set(active[key]["workload_ids"])))
        recipe["postconditions"] = tuple(sorted(recipe["postconditions"]))
        recipes.append(MappingProxyType(recipe))
    return DeploymentSelection(
        profile_sha256=compiled["profile_sha256"],
        configuration_digest=spec["configuration_digest"],
        release_manifest_sha256=manifest_digest,
        packaging_catalog_sha256=packaging_digest,
        deployment_catalog_sha256=deployment_digest,
        enabled_workload_ids=tuple(sorted(enabled)),
        recipes=tuple(recipes),
    )


MAX_VALUES_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class _BindingContext:
    selection: DeploymentSelection
    profile: dict
    manifest: dict
    packaging: dict
    deployment: dict


def _prepare_inputs(*, profile, raw_manifest, packaging_catalog_bytes, deployment_catalog_bytes):
    _bounded_json(profile)
    profile = json.loads(json.dumps(profile))
    selection = compile_selection(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
    )
    return _BindingContext(
        selection=selection,
        profile=profile,
        manifest=_decode(raw_manifest, 16 * 1024 * 1024),
        packaging=_decode(packaging_catalog_bytes, 1024 * 1024),
        deployment=_decode(deployment_catalog_bytes, 1024 * 1024),
    )


def _artifact_closure(bindings, manifest, deployment):
    artifacts = _index(manifest["artifacts"], "artifact_id")
    for family, key in bindings.items():
        if key not in artifacts or artifacts[key]["catalog_id"] != family:
            raise ValueError("binding_artifact")
    # Explicit stack bounds traversal by the schema-limited artifact inventory.
    # Each completed node records its transitive dependencies, excluding itself.
    closures = {}
    visiting = set()
    for root in bindings.values():
        pending = [(root, False)]
        while pending:
            key, exiting = pending.pop()
            if key in closures:
                continue
            if key not in artifacts:
                raise ValueError("binding_artifact_dependency")
            dependencies = artifacts[key]["dependencies"]
            if exiting:
                closure = set(dependencies)
                for dependency in dependencies:
                    closure.update(closures[dependency])
                expected = {
                    family
                    for row in deployment["required_artifact_dependencies"]
                    if row["catalog_id"] == artifacts[key]["catalog_id"]
                    for family in row["requires"]
                }
                if not expected <= {artifacts[dependency]["catalog_id"] for dependency in closure}:
                    raise ValueError("binding_artifact_family_dependency")
                closures[key] = closure
                visiting.remove(key)
            else:
                if key in visiting:
                    raise ValueError("binding_artifact_cycle")
                visiting.add(key)
                pending.append((key, True))
                pending.extend((dependency, False) for dependency in dependencies)
    return tuple(sorted(closures))


@dataclass(frozen=True, slots=True, repr=False)
class CandidateReleaseBinding:
    selection: DeploymentSelection
    canonical_release: bytes
    artifact_closure_ids: tuple[str, ...]
    authenticated: bool = field(default=False, init=False)
    qualified_for_apply: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def release(self):
        return json.loads(self.canonical_release)


def bind_candidate_release(
    *,
    profile,
    raw_manifest,
    packaging_catalog_bytes,
    deployment_catalog_bytes,
    release,
    steps,
    values_bytes,
    worker_builds,
    retained_manifest_bytes,
):
    """Bind one actual release and its logical steps; no per-step Helm ownership."""
    context = _prepare_inputs(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
    )
    return _bind_release(
        context, release, steps, values_bytes, worker_builds, retained_manifest_bytes
    )


def _bind_release(context, release, steps, values_bytes, worker_builds, retained_manifest_bytes):
    _bounded_json(release)
    _bounded_json(steps)
    _validate(release, "deployment-plan", "ProductRelease")
    if type(steps) is not list or not 0 < len(steps) <= 500:
        raise ValueError("binding_steps")
    release = json.loads(json.dumps(release))
    steps = json.loads(json.dumps(steps))
    recipes = {row["id"]: row for row in context.selection.recipes}
    selected_recipes = []
    workloads = set()
    for step in steps:
        _validate(step, "deployment-plan", "LifecycleStep")
        recipe = recipes.get(step["unit_id"])
        if recipe is None or (
            step["release_instance_id"] != release["release_instance_id"]
            or recipe["release_profile"] != release["profile"]
            or recipe["chart_id"] != release["chart_id"]
            or step["phase"] != recipe["phase"]
            or set(step["workload_ids"]) != set(recipe["workload_ids"])
            or not set(recipe["postconditions"]) <= set(step["postcondition_ids"])
        ):
            raise ValueError("binding_step_recipe")
        selected_recipes.append(recipe)
        workloads.update(step["workload_ids"])
    if release["profile"] != "central" and len(steps) != 1:
        raise ValueError("binding_release_multiplicity")
    spec = context.profile["spec"]
    profile = release["profile"]
    if profile == "connector":
        site = next(
            (
                row
                for row in spec["installation"]["kubernetes_sites"]
                if row["site_binding_id"] == release["site_binding_id"]
            ),
            None,
        )
        if site is None or any(
            release[key] != site[key] for key in ("cluster_binding", "namespace", "release_name")
        ):
            raise ValueError("binding_site")
    else:
        if (
            release["site_binding_id"] is not None
            or release["cluster_binding"] != spec["cluster_binding"]
        ):
            raise ValueError("binding_cluster")
        if profile in {"central", "lifecycle"}:
            if release["namespace"] != spec["namespace_bindings"]["control"]:
                raise ValueError("binding_namespace")
        else:
            recipe = selected_recipes[0]
            if recipe["owner"] == "platform":
                operator = next(
                    (
                        row
                        for row in spec["installation"]["operators"]
                        if row["unit_id"] == recipe["id"]
                    ),
                    None,
                )
                if operator is None or any(
                    release[key] != operator[key]
                    for key in ("mode", "namespace", "release_name", "owner_id")
                ):
                    raise ValueError("binding_operator")
            elif release["namespace"] != spec["namespace_bindings"][recipe["namespace_role"]]:
                raise ValueError("binding_namespace")
    if (profile != "upstream" or selected_recipes[0]["owner"] == "deployment") and (
        release["owner_id"] != context.profile["metadata"]["owner"] or release["mode"] != "install"
    ):
        raise ValueError("binding_owner")
    if (release["mode"] == "reuse") != (release["ownership_evidence_ref"] is not None):
        raise ValueError("binding_reuse")
    prefix = spec["project_execution"]["namespace_prefix"]
    if release["cluster_binding"] == spec["cluster_binding"] and (
        release["namespace"] == prefix or release["namespace"].startswith(prefix + "-")
    ):
        raise ValueError("binding_project_namespace")
    if type(values_bytes) is not bytes or not 0 < len(values_bytes) <= MAX_VALUES_BYTES:
        raise ValueError("binding_values")
    if sha256(values_bytes).hexdigest() != release["values_digest"]:
        raise ValueError("binding_values_digest")
    required = {
        family
        for workload in context.packaging["workloads"]
        if workload["id"] in workloads
        for family in workload["artifact_ids"]
    }
    required.add(release["chart_id"])
    if release["artifact_bindings"].keys() != required:
        raise ValueError("binding_artifact_set")
    chart_id = release["artifact_bindings"][release["chart_id"]]
    artifacts = _index(context.manifest["artifacts"], "artifact_id")
    chart = artifacts.get(chart_id)
    if chart is None or chart["kind"] != "chart" or release["source"]["artifact_id"] != chart_id:
        raise ValueError("binding_chart_source")
    if release["source"]["kind"] == "git":
        descriptor = {
            key: release["source"][key] for key in ("repository_binding_id", "commit", "chart_path")
        }
        if (
            descriptor != chart.get("chart_source")
            or descriptor["commit"] != chart["source_commit"]
        ):
            raise ValueError("binding_chart_source")
    closure = _artifact_closure(release["artifact_bindings"], context.manifest, context.deployment)
    if profile != "upstream":
        from aep_deployment.product_chart import _verify_product_values

        _verify_product_values(
            context, release, steps, values_bytes, worker_builds, retained_manifest_bytes
        )
    return CandidateReleaseBinding(
        selection=context.selection,
        canonical_release=json.dumps(release, sort_keys=True).encode(),
        artifact_closure_ids=closure,
    )
