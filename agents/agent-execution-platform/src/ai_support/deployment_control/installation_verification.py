"""Shared original-byte and product-chart observations, never apply authority."""

from __future__ import annotations

import os
import zlib
from dataclasses import dataclass, fields

from ai_support import configuration_artifacts
from ai_support._protected_key import check_cancelled
from ai_support.boundaries._common import Budget
from ai_support.boundaries._tar import tar_members
from ai_support.contracts import canonical_json, strict_json
from ai_support.release_archives import _chart_metadata, verify_release_archives
from ai_support.release_artifacts import _Payloads
from ai_support.release_compatibility import verify_release_compatibility

from .installation_inputs import (
    MAX_BYTES,
    InstallationOriginalInputs,
    _capture,
    _digest,
    _pairs,
    _read_regular,
)

CHART_FILES = frozenset(
    {
        "Chart.yaml",
        "README.md",
        "values.yaml",
        "values.schema.json",
        "templates/NOTES.txt",
        "templates/_helpers.tpl",
        "templates/foundation.yaml",
        "templates/workloads.yaml",
    }
)
MAX_PREVIEW_VALUES_BYTES = 8 * MAX_BYTES


@dataclass(frozen=True, slots=True, repr=False)
class ProductPreviewSelection:
    """Untrusted immutable intent; no verification flags or callbacks are accepted."""

    release_instance_id: str
    values_by_release: tuple[tuple[str, bytes], ...]
    candidate_worker_builds: bytes
    retained_worker_builds: bytes
    expected_release_owners: bytes


def _selection(value):
    if type(value) is not ProductPreviewSelection:
        raise ValueError("installation_preview_selection")
    from .inputs import identity

    identity(value.release_instance_id)
    values = _pairs(value.values_by_release, bytes, 500)
    if (
        any(not 0 < len(raw) <= MAX_PREVIEW_VALUES_BYTES for raw in values.values())
        or sum(map(len, values.values())) > 64 * MAX_BYTES
    ):
        raise ValueError("installation_preview_values")
    for name in ("candidate_worker_builds", "retained_worker_builds", "expected_release_owners"):
        raw = getattr(value, name)
        if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
            raise ValueError("installation_preview_selection")
        parsed = strict_json(raw)
        if canonical_json(parsed) != raw:
            raise ValueError("installation_preview_encoding")
    return value


def _chart_equivalence(raw, *, cancel_event):
    """Compare the inspected selected archive with the installed closed chart."""
    from aep_deployment.product_chart import CHART

    check_cancelled(cancel_event)
    if not 0 < len(raw) <= MAX_BYTES or not raw.startswith(b"\x1f\x8b"):
        raise ValueError("installation_preview_chart")
    decoder = zlib.decompressobj(31)
    expanded = decoder.decompress(raw, 4 * MAX_BYTES + 1)
    if (
        len(expanded) > 4 * MAX_BYTES
        or not decoder.eof
        or decoder.unused_data
        or decoder.unconsumed_tail
    ):
        raise ValueError("installation_preview_chart")
    budget = Budget.create({"max_bytes": 8 * MAX_BYTES, "max_members": 16, "max_depth": 4})
    members = {}
    for entry, name, content, _ in tar_members(expanded, budget, 0, "archive"):
        check_cancelled(cancel_event)
        if not entry.isfile() or entry.sparse is not None or not name.startswith("aep/"):
            raise ValueError("installation_preview_chart")
        relative = name.removeprefix("aep/")
        if relative in members:
            raise ValueError("installation_preview_chart")
        members[relative] = content
    if set(members) != CHART_FILES:
        raise ValueError("installation_preview_chart_members")
    installed = {name: _read_regular(CHART / name, MAX_BYTES) for name in CHART_FILES}
    actual = {str(path.relative_to(CHART)) for path in CHART.rglob("*") if not path.is_dir()}
    if actual != CHART_FILES or any(
        members[name] != installed[name] for name in CHART_FILES - {"Chart.yaml"}
    ):
        raise ValueError("installation_preview_chart_adapter")
    packaged, packaged_raw = _chart_metadata(members["Chart.yaml"], cancel_event=cancel_event)
    local, local_raw = _chart_metadata(installed["Chart.yaml"], cancel_event=cancel_event)
    if packaged_raw != local_raw or packaged.get("dependencies") or local.get("dependencies"):
        raise ValueError("installation_preview_chart_metadata")
    return tuple(sorted(installed.items())), packaged_raw


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedInstallationOriginals:
    profile: bytes
    plan: bytes
    catalog: bytes
    release: bytes
    values: bytes
    chart: bytes
    installed_chart: tuple[tuple[str, bytes], ...]
    chart_metadata: bytes
    artifact_id: str
    configuration_sha256: str
    manifest_sha256: str
    assembly: configuration_artifacts.VerifiedConfigurationAssembly


def _verify_installation_originals(original, selection, cosign, *, cancel_event):
    """Always run the real original-input owners; no caller verification record."""
    from aep_deployment.instance_bindings import DATA
    from aep_deployment.instance_graph import compile_candidate_graph

    check_cancelled(cancel_event)
    original = _capture(original)
    selection = _selection(selection)
    names = {
        "raw_registry",
        "raw_permission_catalog",
        "raw_tenant_budget_policy",
        "raw_global_budget_policy",
        "raw_revision",
        "raw_payload",
        "configuration_signer_identity",
        "configuration_public_key_pem",
        "configuration_bundle_bytes",
        "expected_repository_binding_id",
        "expected_environment_id",
        "expected_deployment_id",
        "raw_manifest",
        "release_public_key_pem",
        "release_bundle_bytes",
        "packaging_catalog_bytes",
        "deployment_catalog_bytes",
    }
    arguments = {
        field.name: getattr(original, field.name)
        for field in fields(InstallationOriginalInputs)
        if field.name in names
    }
    arguments.update(
        configuration_trust_policy=strict_json(original.configuration_trust_policy),
        release_trust_policy=strict_json(original.release_trust_policy),
        release_signature=strict_json(original.release_signature),
        artifact_bytes_by_id=_pairs(original.artifact_bytes_by_id, bytes),
        workload_identity_artifact_bytes_by_id=_pairs(
            original.workload_identity_artifact_bytes_by_id, bytes
        ),
        cosign_executable=cosign,
    )
    verified, snapshot = configuration_artifacts._verify_configuration_references(
        **arguments, cancel_event=cancel_event
    )
    schema = _read_regular(DATA / "domain.schema.json", 2 * MAX_BYTES)
    if schema != snapshot[2]:
        raise ValueError("installation_preview_schema_mirror")
    release_args = dict(
        raw_manifest=original.raw_manifest,
        detached_signature=strict_json(original.release_signature),
        trust_policy=strict_json(original.release_trust_policy),
        public_key_pem=original.release_public_key_pem,
        bundle_bytes=original.release_bundle_bytes,
        cosign_executable=cosign,
        packaging_catalog_bytes=original.packaging_catalog_bytes,
        deployment_catalog_bytes=original.deployment_catalog_bytes,
        configuration_schema_bytes=schema,
        artifact_root=original.artifact_root,
        payload_paths=_pairs(original.payload_paths, str),
    )
    compatibility = verify_release_compatibility(
        **release_args,
        cancel_event=cancel_event,
        evidence_root=original.evidence_root,
        evidence_paths=_pairs(original.evidence_paths, str),
        raw_record=original.raw_record,
        acceptance_catalog_bytes=original.acceptance_catalog_bytes,
        compatibility_catalog_bytes=original.compatibility_catalog_bytes,
        historical_manifest_inputs={
            key: dict(
                raw_manifest=value.raw_manifest,
                detached_signature=strict_json(value.detached_signature),
                public_key_pem=value.public_key_pem,
                bundle_bytes=value.bundle_bytes,
            )
            for key, value in original.historical_manifest_inputs
        },
    )
    archives = verify_release_archives(**release_args, cancel_event=cancel_event)
    manifest_digest = _digest(original.raw_manifest)
    if any(
        digest != manifest_digest
        for digest in (
            verified.assembly.release.manifest.manifest_sha256,
            compatibility.evidence.artifacts.inventory.manifest.manifest_sha256,
            archives.artifacts.inventory.manifest.manifest_sha256,
        )
    ):
        raise ValueError("installation_preview_release_join")
    check_cancelled(cancel_event)
    profile = strict_json(verified.assembly.profile_bytes)
    plan = strict_json(original.raw_plan)
    if canonical_json(plan) != original.raw_plan:
        raise ValueError("installation_preview_plan_encoding")
    histories = {key: value.raw_manifest for key, value in original.historical_manifest_inputs}
    # The compatibility owner must have independently authenticated every retained source.
    if set(histories) != {item.manifest_sha256 for item in compatibility.historical_manifests}:
        raise ValueError("installation_preview_history_join")
    values = _pairs(selection.values_by_release, bytes, 500)
    candidate = compile_candidate_graph(
        profile=profile,
        raw_manifest=original.raw_manifest,
        packaging_catalog_bytes=original.packaging_catalog_bytes,
        deployment_catalog_bytes=original.deployment_catalog_bytes,
        plan=plan,
        values_by_release=values,
        candidate_worker_builds=strict_json(selection.candidate_worker_builds),
        retained_worker_builds=strict_json(selection.retained_worker_builds),
        retained_manifest_bytes=histories,
        expected_release_owners=strict_json(selection.expected_release_owners),
    )
    if plan["configuration_digest"] != verified.assembly.configuration.payload_sha256:
        raise ValueError("installation_preview_configuration_join")
    releases = {row["release_instance_id"]: row for row in candidate.graph.plan["releases"]}
    release = releases.get(selection.release_instance_id)
    if release is None or release["chart_id"] != "chart:aep" or release["mode"] != "install":
        raise ValueError("installation_preview_product_release")
    artifact_id = release["artifact_bindings"]["chart:aep"]
    charts = [chart for chart in archives.charts if chart.artifact_id == artifact_id]
    if len(charts) != 1 or charts[0].name != "aep" or charts[0].origin != "first_party":
        raise ValueError("installation_preview_archive_join")
    payloads = _Payloads(
        original.artifact_root, release_args["payload_paths"], cancel_event=cancel_event
    )
    try:
        chart = payloads.read(
            charts[0].archive_digest, bytes_limit=MAX_BYTES, cancel_event=cancel_event
        )
    finally:
        os.close(payloads.root)
    installed, metadata = _chart_equivalence(chart, cancel_event=cancel_event)
    if metadata != charts[0].metadata_json:
        raise ValueError("installation_preview_archive_join")
    check_cancelled(cancel_event)
    return VerifiedInstallationOriginals(
        verified.assembly.profile_bytes,
        original.raw_plan,
        original.deployment_catalog_bytes,
        canonical_json(release),
        values[selection.release_instance_id],
        chart,
        installed,
        metadata,
        artifact_id,
        verified.assembly.configuration.payload_sha256,
        manifest_digest,
        verified.assembly,
    )
