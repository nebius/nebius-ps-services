"""Compose lifecycle steps with separately owned release instances."""

import json
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256

from aep_deployment.installation_graph import (
    InstallationGraph,
    _snapshot,
    compile_installation_graph,
)
from aep_deployment.instance_bindings import (
    CandidateReleaseBinding,
    DeploymentSelection,
    _bind_release,
    _bounded_json,
    _decode,
    _prepare_inputs,
    _validate,
)
from aep_deployment.plan import delivery_prerequisites, upgrade_errors

MAX_TOTAL_VALUES_BYTES = 64 * 1024 * 1024
MAX_TOTAL_MANIFEST_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class CandidateInstallation:
    selection: DeploymentSelection
    graph: InstallationGraph
    release_bindings: tuple[CandidateReleaseBinding, ...]
    authenticated: bool = field(default=False, init=False)
    qualified_for_apply: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def compile_candidate_graph(
    *,
    profile,
    raw_manifest,
    packaging_catalog_bytes,
    deployment_catalog_bytes,
    plan,
    values_by_release,
    candidate_worker_builds,
    retained_worker_builds,
    retained_manifest_bytes,
    expected_release_owners,
):
    """Validate one structural candidate; never deliver or activate it."""
    candidate_worker_builds = _snapshot(candidate_worker_builds)
    retained_worker_builds = _snapshot(retained_worker_builds)
    if type(retained_manifest_bytes) is not dict:
        raise ValueError("graph_worker_sources")
    retained_manifest_bytes = dict(retained_manifest_bytes)
    context = _prepare_inputs(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
    )
    graph = compile_installation_graph(
        plan=plan,
        candidate_worker_builds=candidate_worker_builds,
        retained_worker_builds=retained_worker_builds,
        expected_release_owners=expected_release_owners,
    )
    plan = graph.plan
    selected = context.selection
    spec = context.profile["spec"]
    if (
        plan["deployment_id"] != context.profile["metadata"]["name"]
        or plan["owner_id"] != context.profile["metadata"]["owner"]
        or plan["cluster_binding"] != spec["cluster_binding"]
        or plan["release_manifest_digest"] != selected.release_manifest_sha256
        or plan["configuration_digest"] != selected.configuration_digest
        or plan["deployment_catalog_digest"] != selected.deployment_catalog_sha256
        or set(plan["enabled_workload_ids"]) != set(selected.enabled_workload_ids)
    ):
        raise ValueError("graph_input_binding")
    releases = {row["release_instance_id"]: row for row in plan["releases"]}
    if type(values_by_release) is not dict or values_by_release.keys() != releases.keys():
        raise ValueError("graph_values_inventory")
    values = dict(values_by_release)
    if (
        any(type(value) is not bytes for value in values.values())
        or sum(len(value) for value in values.values()) > MAX_TOTAL_VALUES_BYTES
    ):
        raise ValueError("graph_values_limit")
    recipes = {row["id"]: row for row in selected.recipes}
    steps = plan["steps"]
    counts = Counter(step["unit_id"] for step in steps)
    if counts.keys() != recipes.keys():
        raise ValueError("graph_unit_inventory")
    if any(
        counts[key] != 1 for key, recipe in recipes.items() if recipe["multiplicity"] == "single"
    ):
        raise ValueError("graph_multiplicity")
    for step in steps:
        recipe = recipes[step["unit_id"]]
        if (
            step["phase"] != recipe["phase"]
            or set(step["workload_ids"]) != set(recipe["workload_ids"])
            or not set(recipe["postconditions"]) <= set(step["postcondition_ids"])
            or (step["release_instance_id"] is not None) != (recipe["release_profile"] is not None)
        ):
            raise ValueError("graph_step_recipe")
        required = {other["step_id"] for other in steps if other["unit_id"] in recipe["needs"]}
        if not required <= set(step["needs"]):
            raise ValueError("graph_prerequisite")
    expected_sites = {site["site_binding_id"] for site in spec["installation"]["kubernetes_sites"]}
    actual_sites = [
        step["site_binding_id"] for step in steps if step["unit_id"] == "site-connector"
    ]
    if len(actual_sites) != len(set(actual_sites)) or set(actual_sites) != expected_sites:
        raise ValueError("graph_sites")
    delivery_prerequisites(releases, steps)
    _verify_build_sources(
        context,
        candidate_worker_builds,
        retained_worker_builds,
        retained_manifest_bytes,
        plan["upgrade_from"],
    )
    bindings = tuple(
        _bind_release(
            context,
            release,
            [step for step in steps if step["release_instance_id"] == key],
            values[key],
            [
                row
                for row in plan["worker_builds"]
                if row["build_id"]
                in {step["build_id"] for step in steps if step["release_instance_id"] == key}
            ],
            {
                digest: raw
                for digest, raw in retained_manifest_bytes.items()
                if digest
                in {
                    row["release_manifest_digest"]
                    for row in plan["worker_builds"]
                    if row["build_id"]
                    in {step["build_id"] for step in steps if step["release_instance_id"] == key}
                    and row["release_manifest_digest"] != selected.release_manifest_sha256
                }
            },
        )
        for key, release in sorted(releases.items())
    )
    return CandidateInstallation(selection=selected, graph=graph, release_bindings=bindings)


def _verify_build_sources(context, candidate, retained, manifests, previous):
    _bounded_json(candidate)
    _bounded_json(retained)
    if not candidate or type(manifests) is not dict:
        raise ValueError("graph_worker_sources")
    candidate = json.loads(json.dumps(candidate))
    retained = json.loads(json.dumps(retained))
    if previous is None:
        if retained:
            raise ValueError("graph_retained_inventory")
    elif (
        {row["build_id"]: row for row in retained}
        != {row["build_id"]: row for row in previous["retained_worker_builds"]}
        or len(previous["retained_worker_builds"]) != len(retained)
        or {row["release_manifest_digest"] for row in retained}
        != set(previous["active_build_manifest_digests"])
    ):
        raise ValueError("graph_retained_inventory")
    needed = {row["release_manifest_digest"] for row in retained}
    if previous is not None:
        needed.add(previous["release_manifest_digest"])
    if manifests.keys() != needed:
        raise ValueError("graph_worker_sources")
    if (
        any(type(value) is not bytes for value in manifests.values())
        or sum(len(value) for value in manifests.values()) > MAX_TOTAL_MANIFEST_BYTES
    ):
        raise ValueError("graph_manifest_limit")
    metadata = {}
    for digest, content in manifests.items():
        value = _decode(content, 16 * 1024 * 1024)
        if sha256(content).hexdigest() != digest:
            raise ValueError("graph_worker_sources")
        _validate(value, "domain", "ReleaseManifest")
        metadata[digest] = {
            key: value[key]
            for key in ("minimum_supported_data_version", "maximum_supported_data_version")
        }
        for row in retained:
            if row["release_manifest_digest"] == digest:
                _worker_image(row, value)
    for row in candidate:
        if row["release_manifest_digest"] != context.selection.release_manifest_sha256 or (
            row["configuration_digest"] != context.selection.configuration_digest
        ):
            raise ValueError("graph_worker_sources")
        _worker_image(row, context.manifest)
    if upgrade_errors(context.manifest, previous, context.deployment, metadata):
        raise ValueError("graph_upgrade")


def _worker_image(row, manifest):
    artifacts = [
        artifact
        for artifact in manifest["artifacts"]
        if artifact["artifact_id"] == row["image_artifact_id"]
    ]
    if (
        len(artifacts) != 1
        or artifacts[0]["catalog_id"] != "image:aep-backend"
        or artifacts[0]["kind"] != "image"
        or artifacts[0]["origin"] != "first_party"
    ):
        raise ValueError("graph_worker_sources")
