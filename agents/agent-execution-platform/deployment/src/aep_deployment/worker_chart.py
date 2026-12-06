"""Explicit pending-worker chart values; no enrollment or runtime authority."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import rfc8785
from jsonschema import Draft7Validator, Draft202012Validator, FormatChecker, ValidationError

from aep_deployment.foundation import DATA, compile_profile
from aep_deployment.plan import INSTANCE_FIELDS, _record, _text
from aep_deployment.runtime_templates import _REPOSITORY, _digest, _positive, parse_input

CHART = DATA / "charts" / "aep-workers"
IDENTITY_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class WorkerChartValues:
    canonical_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def values(self) -> dict:
        return json.loads(self.canonical_bytes)


def compile_worker_values(
    *,
    profile,
    deployment_id,
    instance,
    release_manifest_bytes: bytes,
    environment_id: str,
    resource_profile_id: str,
    service_account_name: str,
    issuer_config_map: str,
) -> WorkerChartValues:
    """Bind explicit rendering inputs; signatures, environment and capacity remain unqualified."""
    try:
        instance = parse_input(rfc8785.dumps(dict(_record(instance, INSTANCE_FIELDS))))
        compiled = compile_profile(profile)
        manifest = parse_input(release_manifest_bytes)
        schema = json.loads((DATA / "domain.schema.json").read_text())
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/ReleaseManifest"}, format_checker=FormatChecker()
        ).validate(manifest)
        spec, metadata = profile["spec"], profile["metadata"]
        manifest_digest = hashlib.sha256(release_manifest_bytes).hexdigest()
        for value in (deployment_id, instance["instance_id"], instance["owner_id"]):
            _text(value)
        _text(instance["build_id"], maximum=128)
        _text(resource_profile_id)
        if (
            deployment_id != metadata["name"]
            or instance["owner_id"] != metadata["owner"]
            or instance["cluster_binding"] != spec["cluster_binding"]
            or instance["namespace"] != spec["namespace_bindings"]["control"]
            or instance["unit_id"] != "workers"
            or instance["mode"] != "install"
            or instance["site_binding_id"] is not None
            or instance["release_manifest_digest"] != manifest_digest
            or spec["release_manifest_digest"] != manifest_digest
            or instance["configuration_digest"] != spec["configuration_digest"]
        ):
            raise ValueError
        policy = spec["resource_management"]
        profiles = policy["workload_profiles"]
        if len({row["profile_id"] for row in profiles}) != len(profiles):
            raise ValueError
        selected = [row for row in profiles if row["profile_id"] == resource_profile_id]
        if len(selected) != 1 or selected[0]["workload_class"] != "control":
            raise ValueError
        resource = selected[0]
        resources = {}
        for side in ("requests", "limits"):
            q = resource[side]
            resources[side] = {
                "cpu": str(_positive(q["cpu_millicores"])) + "m",
                "memory": str(_positive(q["memory_bytes"])),
                "ephemeral-storage": str(_positive(q["ephemeral_bytes"])),
            }
        if any(
            resource["requests"][name] > resource["limits"][name]
            for name in ("cpu_millicores", "memory_bytes", "ephemeral_bytes")
        ) or (
            resource["requests"]["memory_bytes"] != resource["limits"]["memory_bytes"]
            or resource["limits"]["memory_bytes"] < IDENTITY_BYTES
        ):
            raise ValueError
        artifacts = manifest["artifacts"]
        if len({row["artifact_id"] for row in artifacts}) != len(artifacts):
            raise ValueError
        images = [row for row in artifacts if row["catalog_id"] == "image:aep-backend"]
        if len(images) != 1:
            raise ValueError
        image = images[0]
        bindings = _record(instance["artifact_bindings"])
        if (
            bindings.get("image:aep-backend") != image["artifact_id"]
            or image["kind"] != "image"
            or image["origin"] != "first_party"
            or image["transport"] != "oci"
            or image["digest_kind"] != "oci_manifest"
            or image["platforms"] != ["linux/amd64"]
            or _REPOSITORY.fullmatch(image["repository"]) is None
        ):
            raise ValueError
        registry = image["repository"].split("/", 1)[0]
        if ":" in registry and not 0 < int(registry.rsplit(":", 1)[1]) <= 65535:
            raise ValueError
        values = {
            "qualified_for_runtime": False,
            "deployment_id": deployment_id,
            "environment_id": environment_id,
            "owner_id": instance["owner_id"],
            "cluster_binding": instance["cluster_binding"],
            "instance_id": instance["instance_id"],
            "release_name": instance["release_name"],
            "release_namespace": instance["namespace"],
            "build_id": instance["build_id"],
            "service_account_name": service_account_name,
            "issuer_config_map": issuer_config_map,
            "image": image["repository"] + "@sha256:" + image["digest"],
            "resources": resources,
            "inputs": {
                "profile_sha256": compiled["profile_sha256"],
                "resource_profile_id": resource_profile_id,
                "resource_profile_sha256": _digest(resource),
                "resource_policy_sha256": _digest(policy),
                "release_manifest_sha256": manifest_digest,
                "configuration_digest": instance["configuration_digest"],
                "artifact_id": image["artifact_id"],
                "image_digest": image["digest"],
            },
        }
        Draft7Validator(json.loads((CHART / "values.schema.json").read_text())).validate(values)
        content = rfc8785.dumps(values)
    except (KeyError, TypeError, ValueError, ValidationError, RecursionError, UnicodeError):
        raise ValueError("worker_chart_inputs") from None
    return WorkerChartValues(content, hashlib.sha256(content).hexdigest())
