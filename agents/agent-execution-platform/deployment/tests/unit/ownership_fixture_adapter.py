"""Explicit test-only projection of hash-verified slice008 ownership stimuli.

Frozen files and expectations remain historical evidence. This projection tests
current custody predicates; it does not requalify the former multi-chart compiler.
No production caller or compatibility API uses this module.
"""

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_FIELDS = {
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


def adapt_ownership_fixture(inputs, expected=None):
    value = copy.deepcopy(inputs)
    rows = value.pop("instances")
    if type(rows) is not list or any(type(row) is not dict or set(row) != _FIELDS for row in rows):
        raise ValueError("historical_fixture_shape")
    old = {row["instance_id"]: row for row in rows}
    if len(old) != len(rows) or "core" not in old:
        raise ValueError("historical_fixture_shape")
    catalog = json.loads((ROOT / "docs/contracts/deployment.json").read_bytes())
    units = {row["id"]: row for row in catalog["units"]}
    if any(row["unit_id"] not in units for row in old.values()):
        raise ValueError("historical_fixture_unit")
    control = value["profile"]["spec"]["namespace_bindings"]["control"]
    mapped, releases = {}, {}
    for key, row in old.items():
        unit = units[row["unit_id"]]
        kind = unit["release_profile"]
        new_key = "core" if kind == "central" else key
        mapped[key] = new_key
        if kind is None or kind == "central" and key != "core":
            continue
        releases[new_key] = dict(
            release_instance_id=new_key,
            chart_id=unit["chart_id"],
            profile=kind,
            cluster_binding=row["cluster_binding"],
            namespace=control if kind in {"central", "lifecycle"} else row["namespace"],
            release_name=row["release_name"],
            owner_id=row["owner_id"],
            delivery_owner="helm",
            delivery_owner_ref="fixture-delivery-owner",
            mode=row["mode"],
            ownership_evidence_ref=row["ownership_evidence_ref"],
            source=dict(kind="release", artifact_id=unit["chart_id"]),
            values_digest=row["values_digest"],
            delivery_needs=[],
            site_binding_id=row["site_binding_id"],
            operation_id=key + "-operation" if kind == "lifecycle" else None,
            attempt_id="first-attempt" if kind == "lifecycle" else None,
            artifact_bindings={},
        )
    retained = {}

    def visit(obj, old_owner):
        if obj["apiVersion"] == "v1" and obj["kind"] == "List":
            for child in obj["items"]:
                visit(child, old_owner)
            return
        # Namespace custody is explicitly separate from the product Helm release.
        if obj["apiVersion"] == "v1" and obj["kind"] == "Namespace" and old_owner == "foundation":
            mapped[old_owner] = old_owner
        key = mapped.get(old_owner, old_owner)
        if key in releases or old_owner not in old:
            return
        source = old[old_owner]
        group = obj["apiVersion"].split("/")[0] if "/" in obj["apiVersion"] else ""
        identity = dict(
            cluster_binding=source["cluster_binding"],
            api_group=group,
            kind=obj["kind"],
            namespace=obj["metadata"].get("namespace", ""),
            name=obj["metadata"]["name"],
        )
        owner = retained.setdefault(
            key,
            dict(
                owner_instance_id=key,
                owner_id=source["owner_id"],
                cluster_binding=source["cluster_binding"],
                custody_kind="installation-lifecycle",
                resource_keys=[],
            ),
        )
        if identity not in owner["resource_keys"]:
            owner["resource_keys"].append(identity)

    for row in value["rendered"]["objects"]:
        visit(row["object"], row["owner_instance_id"])
    for row in value["rendered"]["objects"]:
        old_key = row["owner_instance_id"]
        row["placement_step_id"] = old_key
        row["owner_instance_id"] = mapped.get(old_key, old_key)
    for row in value["cluster_owners"]:
        row["owner_instance_id"] = mapped.get(row["owner_instance_id"], row["owner_instance_id"])
    observation = value["observations"]
    if observation is not None:
        for row in observation["observed_resources"]:
            old_key = row["owner_instance_id"]
            key = mapped.get(old_key, old_key)
            row["owner_instance_id"] = key
            kind = "retained" if key in retained else "release"
            row.update(
                owner_kind=kind,
                delivery_owner="helm" if kind == "release" else None,
                delivery_owner_ref="fixture-delivery-owner" if kind == "release" else None,
            )
            if old_key in old:
                source = old[old_key]
                release = releases.get(key)
                if row["owner_release_name"] == source["release_name"]:
                    row["owner_release_name"] = release["release_name"] if release else ""
                if row["owner_release_namespace"] == source["namespace"]:
                    row["owner_release_namespace"] = release["namespace"] if release else ""
    steps = [
        dict(
            step_id=key,
            unit_id="installation-reservation"
            if key == "foundation" and key in retained
            else row["unit_id"],
            release_instance_id=mapped[key] if mapped[key] in releases else None,
            site_binding_id=row["site_binding_id"],
        )
        for key, row in old.items()
    ]
    value["plan"] = dict(
        deployment_id=value.pop("deployment_id"),
        releases=list(releases.values()),
        retained_owners=list(retained.values()),
        steps=steps,
    )
    value["catalog"] = catalog
    result = copy.deepcopy(expected)
    if result and "return" in result:
        for row in result["return"]:
            row["placement_step_id"] = row["owner_instance_id"]
            row["api_version"] = (row["api_group"] + "/" if row["api_group"] else "") + "v1"
            key = mapped.get(row["owner_instance_id"], row["owner_instance_id"])
            row["owner_instance_id"] = key
            row["owner_kind"] = "retained" if key in retained else "release"
    return value, result
