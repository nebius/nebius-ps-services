"""Compose one candidate instance graph; structural closure confers no authority."""

import json
from collections import Counter
from dataclasses import dataclass

from aep_deployment.instance_bindings import (
    CandidateInstanceBinding,
    _bind_instance,
    _prepare_inputs,
)
from aep_deployment.selection import DeploymentSelection, _bounded_json, _order, _validate

MAX_INSTANCES = 500
MAX_TOTAL_VALUES_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class CandidateInstanceGraph:
    selection: DeploymentSelection
    bindings: tuple[CandidateInstanceBinding, ...]
    instance_dependencies_verified: bool = True
    target_expansion_verified: bool = False
    authenticated: bool = False
    qualified_for_apply: bool = False
    qualified_for_runtime: bool = False


def compile_candidate_graph(
    *,
    profile,
    raw_manifest,
    packaging_catalog_bytes,
    deployment_catalog_bytes,
    instances,
    values_by_instance,
):
    """Validate the explicit candidate set, never retained builds or live ownership."""
    if type(instances) is not list or not 0 < len(instances) <= MAX_INSTANCES:
        raise ValueError("graph_instances")
    _bounded_json(instances)
    instances = json.loads(json.dumps(instances))
    for instance in instances:
        _validate(instance, "deployment-plan", "Instance")
    identifiers = {instance["instance_id"] for instance in instances}
    if len(identifiers) != len(instances):
        raise ValueError("graph_duplicate")
    if (
        type(values_by_instance) is not dict
        or values_by_instance.keys() != identifiers
        or any(type(key) is not str for key in values_by_instance)
    ):
        raise ValueError("graph_values_inventory")
    # Values are immutable bytes. Copy only the mapping and never return the bytes.
    values_by_instance = dict(values_by_instance)
    if any(value is not None and type(value) is not bytes for value in values_by_instance.values()):
        raise ValueError("graph_values_type")
    if (
        sum(len(value) for value in values_by_instance.values() if value is not None)
        > MAX_TOTAL_VALUES_BYTES
    ):
        raise ValueError("graph_values_limit")
    context = _prepare_inputs(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
    )
    bindings = {
        instance["instance_id"]: _bind_instance(
            context, instance, values_by_instance[instance["instance_id"]]
        )
        for instance in instances
    }
    recipes = {recipe["id"]: recipe for recipe in context.selection.recipes}
    counts = Counter(instance["unit_id"] for instance in instances)
    if counts.keys() != recipes.keys():
        raise ValueError("graph_unit_inventory")
    if any(
        counts[key] != 1 for key, recipe in recipes.items() if recipe["multiplicity"] == "single"
    ):
        raise ValueError("graph_multiplicity")
    expected_sites = {
        site["site_binding_id"]: 1
        for site in context.profile["spec"]["installation"]["kubernetes_sites"]
    }
    if (
        Counter(
            instance["site_binding_id"]
            for instance in instances
            if instance["unit_id"] == "site-connector"
        )
        != expected_sites
    ):
        raise ValueError("graph_sites")
    coordinates = set()
    graph = {}
    instance_recipes = {}
    for instance in instances:
        key = instance["instance_id"]
        recipe = recipes[instance["unit_id"]]
        required = {
            other["instance_id"] for other in instances if other["unit_id"] in recipe["needs"]
        }
        if not required <= set(instance["needs"]):
            raise ValueError("graph_prerequisite")
        graph[key] = set(instance["needs"])
        instance_recipes[key] = recipe
        if recipe["kind"] in {"release", "job"}:
            coordinate = tuple(
                instance[field] for field in ("cluster_binding", "namespace", "release_name")
            )
            if coordinate in coordinates:
                raise ValueError("graph_release_collision")
            coordinates.add(coordinate)
    try:
        order = _order(instance_recipes, graph)
    except ValueError as error:
        code = {
            "selection_prerequisite": "graph_dependency",
            "selection_phase": "graph_phase",
            "selection_cycle": "graph_cycle",
        }[str(error)]
        raise ValueError(code) from None
    return CandidateInstanceGraph(
        selection=context.selection, bindings=tuple(bindings[key] for key in order)
    )
