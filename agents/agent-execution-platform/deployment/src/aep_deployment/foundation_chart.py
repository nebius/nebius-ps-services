"""Compile explicit, unqualified values for the offline static foundation chart."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

import rfc8785
from jsonschema import Draft7Validator, ValidationError

from aep_deployment.foundation import DATA, compile_profile
from aep_deployment.plan import INSTANCE_FIELDS, _record, _text

CHART = DATA / "charts" / "aep-foundation"
_ROLES = ("control", "integrations", "data", "temporal", "observability")


@dataclass(frozen=True, slots=True)
class FoundationChartValues:
    canonical_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def values(self) -> dict:
        """Return a detached JSON object; mutations cannot change this result."""
        return json.loads(self.canonical_bytes)


def compile_foundation_values(*, profile, deployment_id, instance) -> FoundationChartValues:
    """Consume an explicit plan instance; do not verify artifacts or adopt resources.

    The plan owner supplies the existing closed instance record. This adapter
    validates consumed coordinates; other plan fields retain their original owner.
    Its returned digest is the input to that owner's values_digest binding.
    """
    try:
        compiled = compile_profile(profile)
        spec, metadata = profile["spec"], profile["metadata"]
        _record(instance, INSTANCE_FIELDS)
        for value in (deployment_id, instance["instance_id"], instance["owner_id"]):
            _text(value)
        release = _text(instance["release_name"], maximum=53)
        if (
            re.fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", release) is None
            or deployment_id != metadata["name"]
            or instance["owner_id"] != metadata["owner"]
            or instance["cluster_binding"] != spec["cluster_binding"]
            or instance["unit_id"] != "foundation"
            or instance["mode"] != "install"
            or instance["site_binding_id"] is not None
            or instance["namespace"] != spec["namespace_bindings"]["control"]
        ):
            raise ValueError
        quotas = {
            row["metadata"]["namespace"]: row["spec"]["hard"]
            for row in compiled["namespace_resource_quotas"]
        }
        values = {
            "deployment_id": deployment_id,
            "owner_id": instance["owner_id"],
            "cluster_binding": instance["cluster_binding"],
            "instance_id": instance["instance_id"],
            "release_name": release,
            "release_namespace": instance["namespace"],
            "project_namespace_prefix": spec["project_execution"]["namespace_prefix"],
            "namespaces": {
                role: {
                    "name": spec["namespace_bindings"][role],
                    "hard": quotas[spec["namespace_bindings"][role]],
                }
                for role in _ROLES
            },
        }
        Draft7Validator(json.loads((CHART / "values.schema.json").read_text())).validate(values)
        content = rfc8785.dumps(values)
    except (KeyError, TypeError, ValueError, ValidationError, RecursionError):
        raise ValueError("foundation_chart_inputs") from None
    return FoundationChartValues(content, hashlib.sha256(content).hexdigest())
