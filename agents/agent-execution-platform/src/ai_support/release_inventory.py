"""Authenticated catalog and declared inventory closure; no artifact byte claims."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path

from ai_support import _protected_key
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest, verify_release_manifest


@dataclass(frozen=True, slots=True)
class VerifiedReleaseInventory:
    """Bounded observations, not a release-acceptance or activation token."""

    manifest: VerifiedManifest
    packaging_catalog_sha256: str
    deployment_catalog_sha256: str
    configuration_schema_sha256: str
    selected_workload_ids: tuple[str, ...]
    artifact_ids: tuple[str, ...]
    scope: str = "catalog-and-declared-inventory"
    artifact_payloads_verified: bool = False
    evidence_verified: bool = False
    qualified_for_runtime: bool = False


def _text(value):
    if type(value) is not str or not 0 < len(value) <= 512:
        raise ValueError("inventory_catalog_shape")
    return value


def _ids(rows):
    if type(rows) is not list or len(rows) > 500:
        raise ValueError("inventory_catalog_shape")
    values = [_text(value) for value in rows]
    if len(values) != len(set(values)):
        raise ValueError("inventory_catalog_duplicate")
    return set(values)


def _index(rows, field):
    if type(rows) is not list or len(rows) > 500 or any(type(row) is not dict for row in rows):
        raise ValueError("inventory_catalog_shape")
    result = {_text(row.get(field)): row for row in rows}
    if len(result) != len(rows):
        raise ValueError("inventory_catalog_duplicate")
    return result


def _dependency_closure(artifacts):
    graph = {key: set(row["dependencies"]) for key, row in artifacts.items()}
    if any(not dependencies <= graph.keys() for dependencies in graph.values()):
        raise ValueError("inventory_dependency_missing")
    pending = dict(graph)
    closure: dict[str, set[str]] = {}
    while pending:
        ready = {key for key, dependencies in pending.items() if not dependencies}
        if not ready:
            raise ValueError("inventory_dependency_cycle")
        for key in ready:
            reached = set(graph[key])
            for dependency in graph[key]:
                reached.update(closure[dependency])
            closure[key] = reached
        pending = {
            key: dependencies - ready for key, dependencies in pending.items() if key not in ready
        }
    return closure


def _catalog_inventory(manifest, packaging, deployment):
    """Check only consumed catalog projections and declared closure semantics."""
    try:
        if (
            packaging["schema_version"] != 2
            or packaging["platforms"] != manifest["platforms"]
            or packaging["pin_authority"] != "ReleaseManifest"
            or deployment["schema_version"] != 1
            or deployment["packaging_catalog"] != "packaging.json"
        ):
            raise ValueError("inventory_catalog_shape")
        families = _index(packaging["artifacts"], "id")
        workloads = _index(packaging["workloads"], "id")
        units = _index(deployment["units"], "id")
        required = deployment["required_artifact_dependencies"]
        if (
            type(required) is not list
            or len(required) > 500
            or any(type(row) is not dict for row in required)
        ):
            raise ValueError("inventory_catalog_shape")
        excluded = _ids(deployment["excluded_workload_ids"])
        if not families or not workloads or not units:
            raise ValueError("inventory_catalog_shape")
        for family in families.values():
            for field in ("kind", "origin", "name"):
                _text(family[field])
        workload_artifacts = {key: _ids(row["artifact_ids"]) for key, row in workloads.items()}
        baseline = {key for key, row in workloads.items() if _text(row["condition"]) == "baseline"}
        covered = set().union(*(_ids(row["workload_ids"]) for row in units.values()))
        requires: dict[str, set[str]] = {}
        for row in required:
            requires.setdefault(_text(row["catalog_id"]), set()).update(_ids(row["requires"]))
    except (KeyError, TypeError):
        raise ValueError("inventory_catalog_shape") from None
    if (
        any(not ids <= families.keys() for ids in workload_artifacts.values())
        or not requires.keys() <= families.keys()
        or any(not ids <= families.keys() for ids in requires.values())
        or covered & excluded
        or covered | excluded != workloads.keys()
    ):
        raise ValueError("inventory_catalog_reference")
    selected = set(manifest["selected_workload_ids"])
    if not selected <= workloads.keys() or not baseline <= selected or not selected <= covered:
        raise ValueError("inventory_workload_coverage")
    if "cnpg-field-gap" in selected and selected & {"app-db", "app-pooler", "temporal-db"}:
        raise ValueError("inventory_workload_conflict")
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    needed = set().union(*(workload_artifacts[key] for key in selected))
    if not needed <= {row["catalog_id"] for row in artifacts.values()}:
        raise ValueError("inventory_artifact_coverage")
    closure = _dependency_closure(artifacts)
    coordinates = set()
    for key, artifact in artifacts.items():
        family = families.get(artifact["catalog_id"])
        if (
            family is None
            or (family["kind"], family["origin"]) != (artifact["kind"], artifact["origin"])
            or (
                artifact["origin"] in {"first_party", "upstream_assembly"}
                and artifact["name"] != family["name"]
            )
        ):
            raise ValueError("inventory_artifact_identity")
        coordinate = (artifact["kind"], artifact["repository"], artifact["version"])
        if coordinate in coordinates or artifact["version"].lower() in {
            "latest",
            "main",
            "master",
            "head",
        }:
            raise ValueError("inventory_artifact_version")
        coordinates.add(coordinate)
        found = {artifacts[dependency]["catalog_id"] for dependency in closure[key]}
        if not requires.get(artifact["catalog_id"], set()) <= found:
            raise ValueError("inventory_build_closure")
        if artifact["kind"] == "chart" and (
            (artifact["transport"] == "https" and artifact["archive_digest"] != artifact["digest"])
            or (
                artifact["transport"] == "oci"
                and artifact["repository"].rsplit("/", 1)[-1] != artifact["name"]
            )
        ):
            raise ValueError("inventory_chart_identity")
    return tuple(sorted(selected)), tuple(sorted(artifacts))


def verify_release_inventory(
    *,
    raw_manifest: bytes,
    detached_signature,
    trust_policy,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    configuration_schema_bytes: bytes,
    cancel_event: threading.Event,
) -> VerifiedReleaseInventory:
    """Authenticate original manifest and catalog bytes, then check declared closure.

    No caller-supplied verified record is accepted. Configuration schema bytes are
    bound without executing that schema; the installed ContractRegistry remains
    the manifest shape owner. Artifact payloads and evidence are not consumed.
    """
    _protected_key.check_cancelled(cancel_event)
    verified = verify_release_manifest(
        cancel_event=cancel_event,
        raw_manifest=raw_manifest,
        detached_signature=detached_signature,
        trust_policy=trust_policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
    )
    manifest = strict_json(verified.manifest_bytes)
    digests = {}
    for name, content, limit in (
        ("packaging_catalog", packaging_catalog_bytes, 1024 * 1024),
        ("deployment_catalog", deployment_catalog_bytes, 1024 * 1024),
        ("configuration_schema", configuration_schema_bytes, 2 * 1024 * 1024),
    ):
        _protected_key.check_cancelled(cancel_event)
        if type(content) is not bytes or not 0 < len(content) <= limit:
            raise ValueError("inventory_catalog_bytes")
        digest = hashlib.sha256(content).hexdigest()
        if digest != manifest[name + "_digest"]:
            raise ValueError("inventory_catalog_digest")
        digests[name] = digest
    packaging = strict_json(packaging_catalog_bytes)
    deployment = strict_json(deployment_catalog_bytes)
    selected, artifacts = _catalog_inventory(manifest, packaging, deployment)
    _protected_key.check_cancelled(cancel_event)
    return VerifiedReleaseInventory(
        manifest=verified,
        packaging_catalog_sha256=digests["packaging_catalog"],
        deployment_catalog_sha256=digests["deployment_catalog"],
        configuration_schema_sha256=digests["configuration_schema"],
        selected_workload_ids=selected,
        artifact_ids=artifacts,
    )
