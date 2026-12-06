"""Pure workload and recipe selection, not a verified release or compiled plan.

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


def _installation(spec, enabled, self_hosted):
    namespaces = spec["namespace_bindings"]
    if any(
        len(value) > 63 or fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", value) is None
        for value in namespaces.values()
    ):
        raise ValueError("selection_namespace")
    settings = spec["installation"]
    operators = _index(settings["operators"], "unit_id")
    required = {"certificates", "cnpg", "barman"} | ({"kafka-operator"} if self_hosted else set())
    if operators.keys() != required:
        raise ValueError("selection_operators")
    database_scope = {"data", "temporal"} | ({"observability"} if self_hosted else set())
    for key, operator in operators.items():
        watches = set(operator["watch_namespace_refs"])
        if (
            not watches <= namespaces.keys()
            or key in {"cnpg", "barman"}
            and not database_scope <= watches
            or key == "kafka-operator"
            and "observability" not in watches
        ):
            raise ValueError("selection_operator_watch")
    if operators["cnpg"]["namespace"] != operators["barman"]["namespace"]:
        raise ValueError("selection_barman_namespace")
    sites = settings["kubernetes_sites"]
    _index(sites, "site_binding_id")
    if bool(sites) != ("site-connector" in enabled):
        raise ValueError("selection_sites")
    coordinates = [
        (spec["cluster_binding"], operator["namespace"], operator["release_name"])
        for operator in operators.values()
    ] + [(site["cluster_binding"], site["namespace"], site["release_name"]) for site in sites]
    if len(coordinates) != len(set(coordinates)):
        raise ValueError("selection_release_collision")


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
    self_hosted = spec["observability"].get("mode", "external") == "self_hosted"
    optional = set(spec["installation"]["enabled_optional_workload_ids"])
    if not optional <= workloads.keys() or any(
        workloads[key]["condition"] in {"baseline", "self_hosted"} for key in optional
    ):
        raise ValueError("selection_optional")
    enabled = optional | {
        key
        for key, workload in workloads.items()
        if workload["condition"] == "baseline"
        or self_hosted
        and workload["condition"] == "self_hosted"
    }
    available = set(manifest["selected_workload_ids"])
    if enabled & excluded or not enabled <= available or not available <= workloads.keys():
        raise ValueError("selection_inventory")
    for pair in ({"temporal-ui", "codec-decoder"}, {"site-gateway", "site-connector"}):
        if pair & enabled and not pair <= enabled:
            raise ValueError("selection_optional_partner")
    _installation(spec, enabled, self_hosted)
    active = {
        key: unit
        for key, unit in units.items()
        if not unit["workload_ids"] or enabled & set(unit["workload_ids"])
    }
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
