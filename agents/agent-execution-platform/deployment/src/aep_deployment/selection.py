"""Pure workload/unit selection; never a rendered plan or activation authority."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import rfc8785
from jsonschema import Draft202012Validator, ValidationError

from aep_deployment.foundation import _StaticNamespaceError, compile_profile
from aep_deployment.plan import (
    protected_control_deployment_errors,
    protected_control_packaging_errors,
)

DATA = Path(__file__).parent / "data"
_DIAGNOSTICS = {"grafana": "grafana-mcp", "victoriametrics": "victoriametrics-mcp"}
_OPERATORS = {"cnpg", "barman", "certificates", "kafka-operator"}
_NAMESPACE = re.compile(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?")


@dataclass(frozen=True, slots=True)
class WorkloadSelection:
    enabled_workload_ids: tuple[str, ...]
    enabled_unit_ids: tuple[str, ...]
    profile_sha256: str
    packaging_catalog_sha256: str
    deployment_catalog_sha256: str
    declared_workload_ids_sha256: str
    scope: str = "local-workload-selection"
    qualified_for_runtime: bool = False


def _snapshot(value):
    """Detach JSON input and hash its canonical value, not signed wire bytes."""
    try:
        content = rfc8785.dumps(value)
        return json.loads(content), hashlib.sha256(content).hexdigest()
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("selection_input") from None


def _index(rows, field):
    result = {row[field]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError("selection_duplicate")
    return result


def _ids(value):
    if (
        type(value) is not list
        or not value
        or len(value) > 500
        or any(type(item) is not str or not 0 < len(item) <= 512 for item in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError("selection_inventory")
    return set(value)


def _catalog(value, name):
    schema = json.loads((DATA / (name + ".schema.json")).read_text())
    try:
        Draft202012Validator(schema).validate(value)
    except (ValidationError, TypeError, RecursionError):
        raise ValueError("selection_catalog") from None
    return _snapshot(value)


def _namespaces(spec, operators, sites):
    namespaces = spec["namespace_bindings"]
    prefix = spec["project_execution"]["namespace_prefix"]

    def reserved(name):
        return name == prefix or name.startswith(prefix + "-")

    def coordinate(binding):
        return all(
            len(binding[field]) <= limit and _NAMESPACE.fullmatch(binding[field])
            for field, limit in (("namespace", 63), ("release_name", 53))
        )

    # The foundation compiler already validated static names and the project
    # prefix. This owner retains operator and site placement checks.
    for operator in operators.values():
        if (
            not coordinate(operator)
            or reserved(operator["namespace"])
            or not set(operator["watch_namespace_refs"]) <= namespaces.keys()
        ):
            raise ValueError("selection_namespace")
    coordinates = {
        (spec["cluster_binding"], operator["namespace"], operator["release_name"])
        for operator in operators.values()
    }
    if len(coordinates) != len(operators):
        raise ValueError("selection_namespace")
    for site in sites.values():
        identity = (site["cluster_binding"], site["namespace"], site["release_name"])
        if (
            not coordinate(site)
            or identity in coordinates
            or (site["cluster_binding"] == spec["cluster_binding"] and reserved(site["namespace"]))
        ):
            raise ValueError("selection_namespace")
        coordinates.add(identity)


def _optional(spec, optional):
    services = _index(spec["services"], "binding_id")
    integrations = _index(spec["integration_profiles"], "profile_id")
    diagnostics = set()
    for integration in integrations.values():
        workload = _DIAGNOSTICS.get(integration["mcp_server_id"])
        if workload is None:
            continue
        binding = services.get(integration["binding_id"])
        if (
            binding is None
            or binding["kind"] != "telemetry"
            or "telemetry_query_policy" not in integration
        ):
            raise ValueError("selection_diagnostic_target")
        diagnostics.add(workload)
    if (optional & set(_DIAGNOSTICS.values())) - diagnostics:
        raise ValueError("selection_diagnostic_target")
    for pair in ({"temporal-ui", "codec-decoder"}, {"site-gateway", "site-connector"}):
        if optional & pair and not pair <= optional:
            raise ValueError("selection_partner")
    sites = _index(spec["installation"]["kubernetes_sites"], "site_binding_id")
    if bool(sites) != ("site-connector" in optional):
        raise ValueError("selection_site")
    observability = spec["observability"]
    queries = _index(observability["query_bindings"], "query_binding_id")
    grafana = _index(observability["grafana_bindings"], "binding_id")
    for binding in grafana.values():
        if binding.get("mode", "export_only") != "managed":
            continue
        identity = services.get(binding["provisioning_service_binding_id"])
        if (
            "observability-resources" not in optional
            or identity is None
            or identity["kind"] != "telemetry"
            or not set(binding["query_binding_ids"]) <= queries.keys()
        ):
            raise ValueError("selection_provisioning")
    return optional | diagnostics, sites


def _units(deployment, workloads, enabled):
    units = _index(deployment["units"], "id")
    excluded = set(deployment["excluded_workload_ids"])
    covered = set().union(*(set(row["workload_ids"]) for row in units.values()))
    if covered & excluded or covered | excluded != workloads.keys():
        raise ValueError("selection_catalog_reference")
    for unit in units.values():
        if not set(unit["needs"] + unit["optional_needs"]) <= units.keys():
            raise ValueError("selection_catalog_reference")
    selected = {
        key
        for key, row in units.items()
        if not row["workload_ids"] or enabled & set(row["workload_ids"])
    }
    if not enabled <= covered or any(not set(units[key]["needs"]) <= selected for key in selected):
        raise ValueError("selection_unit_dependency")
    pending = {
        key: set(units[key]["needs"]) | (set(units[key]["optional_needs"]) & selected)
        for key in selected
    }
    while pending:
        ready = {key for key, dependencies in pending.items() if not dependencies}
        if not ready:
            raise ValueError("selection_unit_cycle")
        pending = {
            key: dependencies - ready for key, dependencies in pending.items() if key not in ready
        }
    return selected, covered


def select_workloads(
    *, profile, packaging_catalog, deployment_catalog, selected_workload_ids
) -> WorkloadSelection:
    """Select from explicit inputs; read only installed schemas, never targets.

    ``selected_workload_ids`` is the declared release inventory. This function
    does not authenticate that declaration, a manifest, catalogs or payloads.
    Input hashes bind canonical JSON values; they are not signed-wire digests.
    """
    try:
        compiled = compile_profile(profile)
    except _StaticNamespaceError:
        raise ValueError("selection_namespace") from None
    except (ValueError, TypeError, RecursionError):
        raise ValueError("selection_profile") from None
    profile = json.loads(compiled["canonical_profile"])
    packaging, packaging_digest = _catalog(packaging_catalog, "packaging")
    deployment, deployment_digest = _catalog(deployment_catalog, "deployment")
    declared = _ids(selected_workload_ids)
    _, declared_digest = _snapshot(selected_workload_ids)
    workloads = _index(packaging["workloads"], "id")
    baseline = {key for key, row in workloads.items() if row["condition"] == "baseline"}
    spec = profile["spec"]
    optional = set(spec["installation"]["enabled_optional_workload_ids"])
    allowed_optional = {
        key
        for key, row in workloads.items()
        if row["condition"]
        in {"temporal_ui", "diagnostic_mcp", "sites", "observability_provisioning"}
    }
    if not optional <= allowed_optional:
        raise ValueError("selection_optional")
    enabled, sites = _optional(spec, optional)
    enabled |= baseline
    self_hosted = spec["observability"].get("mode", "external") == "self_hosted"
    if self_hosted:
        enabled |= {key for key, row in workloads.items() if row["condition"] == "self_hosted"}
    operators = _index(spec["installation"]["operators"], "unit_id")
    required_operators = _OPERATORS if self_hosted else _OPERATORS - {"kafka-operator"}
    if required_operators != operators.keys():
        raise ValueError("selection_operator")
    if operators["barman"]["namespace"] != operators["cnpg"]["namespace"]:
        raise ValueError("selection_operator_namespace")
    _namespaces(spec, operators, sites)
    required_watch = {"data", "temporal"} | ({"observability"} if self_hosted else set())
    if any(
        not required_watch <= set(operators[key]["watch_namespace_refs"])
        for key in ("cnpg", "barman")
    ) or (
        self_hosted and "observability" not in operators["kafka-operator"]["watch_namespace_refs"]
    ):
        raise ValueError("selection_operator_watch")
    units, covered = _units(deployment, workloads, enabled)
    if protected_control_packaging_errors(packaging) or protected_control_deployment_errors(
        deployment
    ):
        raise ValueError("selection_protected_control")
    if not baseline <= declared or not enabled <= declared or not declared <= covered:
        raise ValueError("selection_inventory")
    return WorkloadSelection(
        tuple(sorted(enabled)),
        tuple(sorted(units)),
        compiled["profile_sha256"],
        packaging_digest,
        deployment_digest,
        declared_digest,
    )
