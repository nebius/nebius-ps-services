"""Closed original-input capture and verification for the private Foundation owner."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import zlib
from dataclasses import dataclass, fields
from pathlib import Path

from aep_deployment.foundation import DATA as DEPLOYMENT_DATA
from aep_deployment.foundation_chart import CHART, compile_foundation_values
from aep_deployment.plan import normalize_owned_resources
from aep_deployment.selection import select_workloads
from jsonschema import Draft202012Validator

from ai_support import configuration_artifacts
from ai_support._protected_key import check_cancelled
from ai_support.boundaries._common import Budget
from ai_support.boundaries._tar import tar_members
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.inputs import identity, protected_read, timestamp
from ai_support.deployment_control.ownership_inputs import _name
from ai_support.login_credentials import KubernetesRuntime
from ai_support.release_archives import _chart_metadata, verify_release_archives
from ai_support.release_artifacts import _Payloads
from ai_support.release_compatibility import verify_release_compatibility

MAX_BYTES = 1024**2
CHART_FILES = frozenset(
    {
        "Chart.yaml",
        "values.yaml",
        "values.schema.json",
        "README.md",
        "templates/_helpers.tpl",
        "templates/NOTES.txt",
        "templates/namespaces.yaml",
        "templates/quotas.yaml",
        "templates/network-policies.yaml",
    }
)


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class FoundationHistoryInput:
    raw_manifest: bytes
    detached_signature: bytes
    public_key_pem: bytes
    bundle_bytes: bytes


@dataclass(frozen=True, slots=True, repr=False)
class FoundationOriginalInputs:
    """Original immutable bytes and exact local file maps, never verified records.

    Trust policy and detached-signature fields contain their original JSON bytes.
    File maps and histories are tuples; the boundary rejects mutable substitutes.
    """

    raw_registry: bytes
    artifact_bytes_by_id: tuple[tuple[str, bytes], ...]
    raw_permission_catalog: bytes
    raw_tenant_budget_policy: bytes
    raw_revision: bytes
    raw_payload: bytes
    configuration_trust_policy: bytes
    configuration_signer_identity: str
    configuration_public_key_pem: bytes
    configuration_bundle_bytes: bytes
    expected_repository_binding_id: str
    expected_environment_id: str
    expected_deployment_id: str
    raw_manifest: bytes
    release_signature: bytes
    release_trust_policy: bytes
    release_public_key_pem: bytes
    release_bundle_bytes: bytes
    packaging_catalog_bytes: bytes
    deployment_catalog_bytes: bytes
    artifact_root: Path
    payload_paths: tuple[tuple[str, str], ...]
    evidence_root: Path
    evidence_paths: tuple[tuple[str, str], ...]
    raw_record: bytes
    acceptance_catalog_bytes: bytes
    compatibility_catalog_bytes: bytes
    historical_manifest_inputs: tuple[tuple[str, FoundationHistoryInput], ...]
    raw_plan: bytes


def _pairs(value, value_type, maximum=2048) -> dict:
    if type(value) is not tuple or len(value) > maximum:
        raise ValueError("foundation_input_map")
    result = {}
    for row in value:
        if (
            type(row) is not tuple
            or len(row) != 2
            or type(row[0]) is not str
            or not 0 < len(row[0]) <= 4096
            or row[0] in result
            or type(row[1]) is not value_type
        ):
            raise ValueError("foundation_input_map")
        result[row[0]] = row[1]
    return result


def _capture(original: FoundationOriginalInputs) -> FoundationOriginalInputs:
    if type(original) is not FoundationOriginalInputs:
        raise ValueError("foundation_original_inputs")
    total = 0
    for field in fields(original):
        value = getattr(original, field.name)
        if field.type == "bytes":
            if type(value) is not bytes or not 0 < len(value) <= MAX_BYTES:
                raise ValueError("foundation_original_bytes")
            total += len(value)
        elif field.type == "str":
            identity(value)
        elif field.type == "Path" and (not isinstance(value, Path) or not value.is_absolute()):
            raise ValueError("foundation_original_path")
    if total > 16 * MAX_BYTES:
        raise ValueError("foundation_original_bytes")
    artifacts = _pairs(original.artifact_bytes_by_id, bytes)
    if (
        any(len(value) > MAX_BYTES for value in artifacts.values())
        or sum(map(len, artifacts.values())) > 16 * MAX_BYTES
    ):
        raise ValueError("foundation_original_bytes")
    _pairs(original.payload_paths, str)
    _pairs(original.evidence_paths, str)
    histories = _pairs(original.historical_manifest_inputs, FoundationHistoryInput, 32)
    for digest, history in histories.items():
        if digest != _digest(history.raw_manifest):
            raise ValueError("foundation_history")
        for field in fields(history):
            value = getattr(history, field.name)
            if type(value) is not bytes or not 0 < len(value) <= MAX_BYTES:
                raise ValueError("foundation_history")
    return original


def _protected_object(path: Path, expected: set[str]) -> tuple[dict, bytes]:
    raw = protected_read(path, 8192)
    value = strict_json(raw, max_bytes=8192)
    if type(value) is not dict or set(value) != expected or canonical_json(value) != raw:
        raise ValueError("foundation_protected_input")
    return value, raw


def _target(path: Path) -> tuple[dict, bytes, KubernetesRuntime]:
    value, raw = _protected_object(
        path,
        {
            "schema_version",
            "api_origin",
            "ca_file",
            "token_file",
            "deployment_id",
            "environment_id",
            "owner_id",
            "cluster_binding",
            "control_namespace",
        },
    )
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError("foundation_target")
    for key in ("deployment_id", "environment_id", "owner_id", "cluster_binding"):
        identity(value[key])
    _name(value["control_namespace"], namespace=True)
    runtime = KubernetesRuntime(
        value["api_origin"], value["control_namespace"], value["ca_file"], value["token_file"]
    )
    if runtime.api_origin != value["api_origin"]:
        raise ValueError("foundation_target")
    return value, raw, runtime


def _invocation(path: Path) -> tuple[dict, bytes]:
    value, raw = _protected_object(
        path,
        {
            "schema_version",
            "operation_id",
            "attempt_id",
            "expires_at",
            "helm_version",
            "helm_sha256",
            "cosign_sha256",
        },
    )
    if (
        type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["helm_version"] != "4.3.2"
    ):
        raise ValueError("foundation_invocation")
    for key in ("operation_id", "attempt_id"):
        identity(value[key])
    for key in ("helm_sha256", "cosign_sha256"):
        if type(value[key]) is not str or re.fullmatch(r"[0-9a-f]{64}", value[key]) is None:
            raise ValueError("foundation_tool")
    timestamp(value["expires_at"])
    return value, raw


def _read_regular(path: Path, limit: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ValueError("foundation_file")
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        named = path.lstat()

    def pin(info):
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    if len(raw) != before.st_size or pin(before) != pin(after) or pin(after) != pin(named):
        raise ValueError("foundation_file_changed")
    return raw


def _chart_members(raw: bytes) -> dict[str, bytes]:
    if not 0 < len(raw) <= MAX_BYTES or not raw.startswith(b"\x1f\x8b"):
        raise ValueError("foundation_chart")
    decoder = zlib.decompressobj(31)
    expanded = decoder.decompress(raw, 4 * MAX_BYTES + 1)
    if (
        len(expanded) > 4 * MAX_BYTES
        or not decoder.eof
        or decoder.unused_data
        or decoder.unconsumed_tail
    ):
        raise ValueError("foundation_chart")
    budget = Budget.create({"max_bytes": 8 * MAX_BYTES, "max_members": 16, "max_depth": 4})
    result = {}
    for entry, name, content, _ in tar_members(expanded, budget, 0, "archive"):
        if not entry.isfile() or entry.sparse is not None or not name.startswith("aep-foundation/"):
            raise ValueError("foundation_chart")
        result[name.removeprefix("aep-foundation/")] = content
    if set(result) != CHART_FILES:
        raise ValueError("foundation_chart_members")
    return result


def _chart_equivalence(raw: bytes, *, cancel_event: threading.Event) -> dict[str, bytes]:
    members = _chart_members(raw)
    installed = {name: _read_regular(CHART / name, MAX_BYTES) for name in CHART_FILES}
    actual_paths = {str(path.relative_to(CHART)) for path in CHART.rglob("*") if not path.is_dir()}
    if actual_paths != CHART_FILES or any(
        members[name] != installed[name] for name in CHART_FILES - {"Chart.yaml"}
    ):
        raise ValueError("foundation_chart_adapter")
    packaged, packaged_raw = _chart_metadata(members["Chart.yaml"], cancel_event=cancel_event)
    local, local_raw = _chart_metadata(installed["Chart.yaml"], cancel_event=cancel_event)
    if packaged_raw != local_raw or packaged.get("dependencies") or local.get("dependencies"):
        raise ValueError("foundation_chart_metadata")
    return installed


@dataclass(frozen=True, slots=True, repr=False)
class _Prepared:
    original: FoundationOriginalInputs
    profile: bytes
    plan: bytes
    instance: bytes
    values: bytes
    chart: bytes
    chart_artifact_id: str
    installed: tuple[tuple[str, bytes], ...]
    schema: bytes


def _recheck(prepared: _Prepared) -> None:
    if (
        configuration_artifacts._schemas()[2] != prepared.schema
        or _read_regular(DEPLOYMENT_DATA / "domain.schema.json", 2 * MAX_BYTES) != prepared.schema
        or any(
            _read_regular(CHART / name, MAX_BYTES) != content
            for name, content in prepared.installed
        )
    ):
        raise ValueError("foundation_installed_input_changed")


@dataclass(frozen=True, slots=True, repr=False)
class _Authority:
    """Private captured originals, checked by fixed consumers after their waits."""

    prepared: _Prepared
    target_path: Path
    target_raw: bytes
    invocation_path: Path
    invocation_raw: bytes
    runtime: KubernetesRuntime
    ca: bytes
    bearer: bytes
    helm_executable: Path
    cosign_executable: Path
    root: Path
    cancel_event: threading.Event

    def check(self) -> None:
        from ai_support.deployment_control.kubernetes_ownership import _now

        check_cancelled(self.cancel_event)
        _recheck(self.prepared)
        if (
            protected_read(self.target_path, 8192) != self.target_raw
            or protected_read(self.invocation_path, 8192) != self.invocation_raw
            or protected_read(self.runtime.ca_file, 65536) != self.ca
            or protected_read(self.runtime.token_file, 16384) != self.bearer
        ):
            raise ValueError("foundation_authority_changed")
        invocation = strict_json(self.invocation_raw, max_bytes=8192)
        for name, expected in (
            ("chart.tgz", self.prepared.chart),
            ("values.json", self.prepared.values),
        ):
            if _read_regular(self.root / name, MAX_BYTES) != expected:
                raise ValueError("foundation_snapshot_changed")
        for executable, name in (
            (self.helm_executable, "helm"),
            (self.cosign_executable, "cosign"),
        ):
            if (
                _digest(_read_regular(executable, 160 * MAX_BYTES)) != invocation[name + "_sha256"]
                or _digest(_read_regular(self.root / name, 160 * MAX_BYTES))
                != invocation[name + "_sha256"]
            ):
                raise ValueError("foundation_tool_changed")
        if timestamp(invocation["expires_at"]) <= _now():
            raise ValueError("foundation_expired")
        check_cancelled(self.cancel_event)


def _verify(
    original: FoundationOriginalInputs, target: dict, cosign: Path, *, cancel_event: threading.Event
) -> _Prepared:
    from aep_deployment.plan import plan_errors

    check_cancelled(cancel_event)
    original = _capture(original)
    arguments = {
        field.name: getattr(original, field.name)
        for field in fields(original)
        if field.name
        in {
            "raw_registry",
            "raw_permission_catalog",
            "raw_tenant_budget_policy",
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
    }
    arguments.update(
        configuration_trust_policy=strict_json(original.configuration_trust_policy),
        release_trust_policy=strict_json(original.release_trust_policy),
        release_signature=strict_json(original.release_signature),
        artifact_bytes_by_id=_pairs(original.artifact_bytes_by_id, bytes),
        cosign_executable=cosign,
    )
    verified, snapshot = configuration_artifacts._verify_configuration_references(
        **arguments, cancel_event=cancel_event
    )
    schema = _read_regular(DEPLOYMENT_DATA / "domain.schema.json", 2 * MAX_BYTES)
    if schema != snapshot[2]:
        raise ValueError("foundation_schema_mirror")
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
            key: {
                "raw_manifest": value.raw_manifest,
                "detached_signature": strict_json(value.detached_signature),
                "public_key_pem": value.public_key_pem,
                "bundle_bytes": value.bundle_bytes,
            }
            for key, value in original.historical_manifest_inputs
        },
    )
    archives = verify_release_archives(**release_args, cancel_event=cancel_event)
    check_cancelled(cancel_event)
    manifest = strict_json(verified.assembly.release.manifest.manifest_bytes)
    if any(
        value != _digest(original.raw_manifest)
        for value in (
            compatibility.evidence.artifacts.inventory.manifest.manifest_sha256,
            archives.artifacts.inventory.manifest.manifest_sha256,
        )
    ):
        raise ValueError("foundation_release_join")
    profile, plan = strict_json(verified.assembly.profile_bytes), strict_json(original.raw_plan)
    if canonical_json(plan) != original.raw_plan:
        raise ValueError("foundation_plan_encoding")
    Draft202012Validator(
        strict_json(_read_regular(DEPLOYMENT_DATA / "deployment-plan.schema.json", MAX_BYTES))
    ).validate(plan)
    spec = profile["spec"]
    if plan["upgrade_from"] is not None or (
        plan["deployment_id"],
        plan["cluster_binding"],
        plan["configuration_digest"],
        plan["release_manifest_digest"],
        profile["metadata"]["name"],
        profile["metadata"]["owner"],
        original.expected_environment_id,
        spec["namespace_bindings"]["control"],
    ) != (
        target["deployment_id"],
        target["cluster_binding"],
        verified.assembly.configuration.payload_sha256,
        _digest(original.raw_manifest),
        target["deployment_id"],
        target["owner_id"],
        target["environment_id"],
        target["control_namespace"],
    ):
        raise ValueError("foundation_target_join")
    packaging, catalog = (
        strict_json(original.packaging_catalog_bytes),
        strict_json(original.deployment_catalog_bytes),
    )
    selection = select_workloads(
        profile=profile,
        packaging_catalog=packaging,
        deployment_catalog=catalog,
        selected_workload_ids=manifest["selected_workload_ids"],
    )
    manifests = {_digest(original.raw_manifest): manifest} | {
        key: strict_json(value.raw_manifest) for key, value in original.historical_manifest_inputs
    }
    errors = plan_errors(
        plan,
        catalog,
        packaging,
        manifests,
        {
            "installation": spec["installation"],
            "namespace_bindings": spec["namespace_bindings"],
            "observability_mode": spec["observability"].get("mode", "external"),
            "services": spec["services"],
            "integration_profiles": spec["integration_profiles"],
            "configuration_digest": verified.assembly.configuration.payload_sha256,
        },
    )
    if errors or set(selection.enabled_workload_ids) != set(plan["enabled_workload_ids"]):
        raise ValueError("foundation_full_plan")
    instances = [row for row in plan["instances"] if row["unit_id"] == "foundation"]
    if len(instances) != 1:
        raise ValueError("foundation_instance")
    instance = instances[0]
    values = compile_foundation_values(
        profile=profile, deployment_id=target["deployment_id"], instance=instance
    )
    artifact_id = instance["artifact_bindings"].get("chart:aep-foundation")
    artifacts = [row for row in manifest["artifacts"] if row["artifact_id"] == artifact_id]
    if (
        len(artifacts) != 1
        or artifacts[0]["catalog_id"] != "chart:aep-foundation"
        or artifacts[0]["name"] != "aep-foundation"
        or instance["values_digest"] != values.sha256
    ):
        raise ValueError("foundation_chart_binding")
    payloads = _Payloads(
        original.artifact_root, _pairs(original.payload_paths, str), cancel_event=cancel_event
    )
    try:
        chart = payloads.read(
            artifacts[0]["archive_digest"], bytes_limit=MAX_BYTES, cancel_event=cancel_event
        )
    finally:
        os.close(payloads.root)
    installed = _chart_equivalence(chart, cancel_event=cancel_event)
    return _Prepared(
        original,
        verified.assembly.profile_bytes,
        original.raw_plan,
        canonical_json(instance),
        values.canonical_bytes,
        chart,
        artifact_id,
        tuple(sorted(installed.items())),
        schema,
    )


def _normalize_render(prepared: _Prepared, objects: tuple[dict, ...]) -> None:
    profile, instance, plan = (
        strict_json(prepared.profile),
        strict_json(prepared.instance),
        strict_json(prepared.plan),
    )
    values = strict_json(prepared.values)
    expected_objects: dict[tuple[str, str, str, str], dict[str, object] | None] = {}
    for role, namespace in values["namespaces"].items():
        name = namespace["name"]
        if role != "control":
            expected_objects[("v1", "Namespace", "", name)] = None
        expected_objects[("v1", "ResourceQuota", name, "aep-foundation-quota")] = {
            "hard": namespace["hard"]
        }
        expected_objects[
            ("networking.k8s.io/v1", "NetworkPolicy", name, "aep-foundation-default-deny")
        ] = {"podSelector": {}, "policyTypes": ["Ingress", "Egress"], "ingress": [], "egress": []}
    for obj in objects:
        meta = obj["metadata"]
        key = obj["apiVersion"], obj["kind"], meta.get("namespace", ""), meta["name"]
        if (
            key not in expected_objects
            or obj.get("spec") != expected_objects.pop(key)
            or meta.get("annotations")
            != {
                "helm.sh/resource-policy": "keep",
                "aep.nebius.com/deployment-id": values["deployment_id"],
                "aep.nebius.com/owner-id": values["owner_id"],
                "aep.nebius.com/cluster-binding": values["cluster_binding"],
                "aep.nebius.com/instance-id": values["instance_id"],
            }
            or meta.get("labels", {}).get("app.kubernetes.io/managed-by") != "Helm"
        ):
            raise ValueError("foundation_render_spec")
    if expected_objects:
        raise ValueError("foundation_render_count")
    grants = {
        (instance["cluster_binding"], "", "Namespace", "", name): instance["instance_id"]
        for role, name in profile["spec"]["namespace_bindings"].items()
        if role != "control"
    }

    def tuples(value):
        if type(value) is list:
            return tuple(map(tuples, value))
        if type(value) is dict:
            return {key: tuples(child) for key, child in value.items()}
        return value

    normalized = normalize_owned_resources(
        profile=tuples(profile),
        deployment_id=plan["deployment_id"],
        instances=(tuples(instance),),
        cluster_owners=grants,
        observations=None,
        rendered={
            "kind_scopes": {
                ("", "v1", "Namespace"): "Cluster",
                ("", "v1", "ResourceQuota"): "Namespaced",
                ("networking.k8s.io", "v1", "NetworkPolicy"): "Namespaced",
            },
            "objects": tuple(
                {"owner_instance_id": instance["instance_id"], "object": tuples(obj)}
                for obj in objects
            ),
        },
    )
    expected = [
        row
        for row in plan["rendered_resources"]
        if row["owner_instance_id"] == instance["instance_id"]
    ]
    if (
        sorted(map(canonical_json, expected))
        != sorted(canonical_json(dict(row)) for row in normalized)
        or len(normalized) != 14
    ):
        raise ValueError("foundation_render_plan")
