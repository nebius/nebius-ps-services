"""Bounded candidate recipe inputs, not the installation compiler or a verified plan.

Callers supply bytes, never authentication booleans or forged verifier records.
Digest equality here proves identity only. The eventual compiler must compose
the canonical release verifier before rendering, ownership checks or apply.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from pathlib import Path
from re import fullmatch
from types import MappingProxyType

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from aep_deployment.foundation import compile_profile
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
            or (unit["kind"] in {"release", "job"}) != (unit["chart_id"] is not None)
            or unit["chart_id"] is not None
            and unit["chart_id"] not in families
        ):
            raise ValueError("selection_recipe")
        for workload_id in unit["workload_ids"]:
            workload = workloads[workload_id]
            if workload["chart_id"] is not None and workload["chart_id"] != unit["chart_id"]:
                raise ValueError("selection_chart_owner")
            if (
                workload["kind"] == "Pod"
                and workload["owner"] == "controller"
                and unit["kind"] in {"release", "job"}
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
class CandidateInstanceBinding:
    selection: DeploymentSelection
    instance: Mapping
    artifact_closure_ids: tuple[str, ...]
    authenticated: bool = False
    instance_dependencies_verified: bool = False
    qualified_for_apply: bool = False
    qualified_for_runtime: bool = False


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


def _coordinates(instance, recipe, profile):
    spec = profile["spec"]
    unit = recipe["id"]
    if unit == "site-connector":
        site = next(
            (
                row
                for row in spec["installation"]["kubernetes_sites"]
                if row["site_binding_id"] == instance["site_binding_id"]
            ),
            None,
        )
        if site is None or any(
            instance[key] != site[key] for key in ("cluster_binding", "namespace", "release_name")
        ):
            raise ValueError("binding_site")
    elif instance["site_binding_id"] is not None:
        raise ValueError("binding_site")
    elif instance["cluster_binding"] != spec["cluster_binding"]:
        raise ValueError("binding_cluster")
    if recipe["owner"] == "platform":
        operator = next(
            (row for row in spec["installation"]["operators"] if row["unit_id"] == unit), None
        )
        if operator is None or any(
            instance[key] != operator[key]
            for key in ("mode", "namespace", "release_name", "owner_id")
        ):
            raise ValueError("binding_operator")
    elif unit != "site-connector":
        expected = (
            ""
            if recipe["namespace_role"] == "none"
            else spec["namespace_bindings"].get(recipe["namespace_role"])
        )
        if expected is None or instance["namespace"] != expected:
            raise ValueError("binding_namespace")
    if recipe["owner"] == "deployment" and instance["owner_id"] != profile["metadata"]["owner"]:
        raise ValueError("binding_owner")
    prefix = spec["project_execution"]["namespace_prefix"]
    if (
        instance["mode"] != "reference"
        and instance["cluster_binding"] == spec["cluster_binding"]
        and (instance["namespace"] == prefix or instance["namespace"].startswith(prefix + "-"))
    ):
        raise ValueError("binding_project_namespace")


def _values(instance, recipe, values_bytes):
    helm = recipe["kind"] in {"release", "job"}
    if instance["mode"] == "reuse":
        if recipe["owner"] != "platform" or not instance["ownership_evidence_ref"]:
            raise ValueError("binding_reuse")
    elif instance["mode"] != ("install" if helm or recipe["kind"] == "credential" else "reference"):
        raise ValueError("binding_mode")
    if helm:
        if any(
            fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", instance[key]) is None
            for key in ("namespace", "release_name")
        ):
            raise ValueError("binding_helm_name")
        if type(values_bytes) is not bytes or not 0 < len(values_bytes) <= MAX_VALUES_BYTES:
            raise ValueError("binding_values")
        if sha256(values_bytes).hexdigest() != instance["values_digest"]:
            raise ValueError("binding_values_digest")
    elif (
        instance["release_name"]
        or instance["values_digest"] is not None
        or values_bytes is not None
    ):
        raise ValueError("binding_non_helm_values")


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


def bind_candidate_instance(
    *,
    profile,
    raw_manifest,
    packaging_catalog_bytes,
    deployment_catalog_bytes,
    instance,
    values_bytes,
):
    """Validate explicit candidate identities; never infer versions or grant authority.

    No retained worker build, whole-plan dependency, live ownership, signature,
    values semantics, renderer or apply claim follows from this pure result.
    """
    context = _prepare_inputs(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
    )
    return _bind_instance(context, instance, values_bytes)


def _bind_instance(context, instance, values_bytes):
    selection = context.selection
    _bounded_json(instance)
    _validate(instance, "deployment-plan", "Instance")
    # Detach caller-owned records before returning recursively immutable fields.
    instance = json.loads(json.dumps(instance))
    recipe = next((row for row in selection.recipes if row["id"] == instance["unit_id"]), None)
    if recipe is None:
        raise ValueError("binding_unit")
    if (
        instance["release_manifest_digest"] != selection.release_manifest_sha256
        or instance["configuration_digest"] != selection.configuration_digest
    ):
        raise ValueError("binding_digest")
    if (recipe["id"] == "workers") != (instance["build_id"] is not None):
        raise ValueError("binding_build")
    if instance["instance_id"] in instance["needs"]:
        raise ValueError("binding_self_dependency")
    if not set(recipe["postconditions"]) <= set(instance["postcondition_ids"]):
        raise ValueError("binding_postcondition")
    _coordinates(instance, recipe, context.profile)
    _values(instance, recipe, values_bytes)
    required = {
        family
        for workload in context.packaging["workloads"]
        if workload["id"] in recipe["workload_ids"]
        for family in workload["artifact_ids"]
    }
    if instance["artifact_bindings"].keys() != required:
        raise ValueError("binding_artifact_set")
    closure = _artifact_closure(instance["artifact_bindings"], context.manifest, context.deployment)
    frozen = {
        key: MappingProxyType(value)
        if isinstance(value, dict)
        else tuple(value)
        if isinstance(value, list)
        else value
        for key, value in instance.items()
    }
    return CandidateInstanceBinding(
        selection=selection, instance=MappingProxyType(frozen), artifact_closure_ids=closure
    )
