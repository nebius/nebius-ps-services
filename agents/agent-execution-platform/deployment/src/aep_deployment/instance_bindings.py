"""Bind one explicit, unauthenticated candidate instance without external effects."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from re import fullmatch
from types import MappingProxyType

from aep_deployment.selection import (
    DeploymentSelection,
    _bounded_json,
    _decode,
    _index,
    _validate,
    compile_selection,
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
