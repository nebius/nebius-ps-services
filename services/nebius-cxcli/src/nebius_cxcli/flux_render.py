"""Flux rendering orchestration (generic Helm release model)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from . import kubernetes_process
from .cluster_config import cluster_rows, soperator_row
from .component_defaults import (
    resolve_component_defaults,
    set_component_path,
)
from .component_instances import component_instance_id, component_type_id
from .component_sources import component_input_binding_ref
from .component_wiring import (
    _UNRESOLVED,
    component_entry_lookup,
    component_output_ref,
    input_binding_conflicts,
    output_lookup,
    resolve_component_output_value,
    resolve_input_binding_source,
)
from .components import component_entries, component_entry_chart_name, soperator_install_entry
from .deploy_targets import (
    app_chart_target_ref,
    enabled_cluster_target_refs,
    flux_target_dir,
)
from .grafana_database import database_component_id, database_readiness_patch
from .helm_chart_versions import exact_helm_chart_version
from .mk8s_gpu import (
    mk8s_gpu_flux_release_dependencies,
    mk8s_gpu_flux_release_post_render_patches,
)
from .mysterybox_eso import (
    MYSTERYBOX_ESO_MANAGED_LABEL,
    MYSTERYBOX_ESO_MANAGED_VALUE,
    mysterybox_eso_extra_objects_for_target,
)
from .nfs_csi import NFS_CSI_APP_ID, nfs_instance_id_for_target
from .observability import (
    _grafana_app_id,
    materialize_observability_app_values,
    soperator_target_refs,
)
from .paths import ProjectPaths
from .runtime_config import to_plain_data
from .soperator_adapter import (
    SOPERATOR_ADAPTER_NAMESPACE,
    SOPERATOR_LIFECYCLE_LABEL,
    SOPERATOR_LIFECYCLE_RECREATABLE,
    SOPERATOR_LIFECYCLE_SHARED,
    SOPERATOR_VALUES_CONFIGMAP,
    SOPERATOR_VALUES_NAMESPACE,
    compile_upstream_soperator_values,
    render_soperator_adapter_documents,
    render_soperator_monitoring_dashboard_documents,
    require_reviewed_soperator_monitoring_dashboards,
    soperator_monitoring_dashboards_require_post_flux,
)
from .soperator_checks_login import bind_checks_login
from .soperator_child_charts import SOPERATOR_APP_ID
from .soperator_flux_graph import (
    render_soperator_flux_graph_documents,
    soperator_graph_post_render_patches,
)
from .soperator_registration import (
    soperator_registration_is_accepted,
)
from .soperator_release import (
    SOPERATOR_UPSTREAM_UMBRELLA_CHART,
    SoperatorArtifactRequest,
    SoperatorReleaseSnapshot,
    soperator_release_snapshot_path,
    write_soperator_release_snapshot,
)
from .soperator_release_resolver import (
    current_frozen_soperator_release,
    freeze_soperator_release,
)

_CLUSTER_SCOPED_RENDER_KINDS = {
    ("", "Namespace"),
    ("", "Node"),
    ("", "PersistentVolume"),
    ("admissionregistration.k8s.io", "MutatingWebhookConfiguration"),
    ("admissionregistration.k8s.io", "ValidatingWebhookConfiguration"),
    ("apiextensions.k8s.io", "CustomResourceDefinition"),
    ("apiregistration.k8s.io", "APIService"),
    ("gateway.networking.k8s.io", "GatewayClass"),
    ("networking.k8s.io", "IngressClass"),
    ("node.k8s.io", "RuntimeClass"),
    ("rbac.authorization.k8s.io", "ClusterRole"),
    ("rbac.authorization.k8s.io", "ClusterRoleBinding"),
    ("scheduling.k8s.io", "PriorityClass"),
    ("storage.k8s.io", "CSIDriver"),
    ("storage.k8s.io", "CSINode"),
    ("storage.k8s.io", "StorageClass"),
    ("storage.k8s.io", "VolumeAttachment"),
}
_CERT_MANAGER_CERTIFICATE_API_VERSION = "cert-manager.io/v1"
_CERT_MANAGER_PRIVATE_KEY_ROTATION_POLICY = "Always"


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _write_text(path: Path, content: str) -> None:
    _ensure_parent(path)
    path.write_text(content, encoding="utf-8")


def _helm_repository_doc(name: str, url: str, *, repo_type: str = "default") -> dict[str, Any]:
    spec: dict[str, Any] = {"interval": "30m", "url": url}
    if repo_type == "oci":
        spec["type"] = "oci"
    return {
        "apiVersion": "source.toolkit.fluxcd.io/v1",
        "kind": "HelmRepository",
        "metadata": {"name": name, "namespace": "flux-system"},
        "spec": spec,
    }


def _oci_repository_doc(
    name: str,
    url: str,
    *,
    digest: str,
    labels: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "apiVersion": "source.toolkit.fluxcd.io/v1",
        "kind": "OCIRepository",
        "metadata": {
            "name": name,
            "namespace": "flux-system",
            **({"labels": dict(labels)} if labels else {}),
        },
        "spec": {
            "interval": "30m",
            "url": url,
            "layerSelector": {
                "mediaType": "application/vnd.cncf.helm.chart.content.v1.tar+gzip",
                "operation": "copy",
            },
            "ref": {"digest": digest},
        },
    }


def _git_repository_doc(name: str, url: str, ref: str) -> dict[str, Any]:
    return {
        "apiVersion": "source.toolkit.fluxcd.io/v1",
        "kind": "GitRepository",
        "metadata": {"name": name, "namespace": "flux-system"},
        "spec": {"interval": "5m", "url": url, "ref": {"branch": ref}},
    }


def _dump_yaml(document: object) -> str:
    """Serialize a rendered document with sorted keys.

    Render input reaches this module in authored order from ``config.yaml`` and
    in sorted order from a stored manifest; sorting here makes both produce the
    same bytes, and so the same generation identity.
    """

    return str(yaml.safe_dump(document, sort_keys=True))


def _multi_doc_yaml(docs: list[dict[str, Any]]) -> str:
    return "\n---\n".join(_dump_yaml(doc).strip() for doc in docs) + "\n"


def _api_group(api_version: object) -> str:
    if not isinstance(api_version, str) or "/" not in api_version:
        return ""
    return api_version.split("/", maxsplit=1)[0]


def _local_chart_doc_needs_namespace(doc: dict[str, Any]) -> bool:
    kind = str(doc.get("kind", "")).strip()
    if not kind:
        return False
    return (_api_group(doc.get("apiVersion")), kind) not in _CLUSTER_SCOPED_RENDER_KINDS


def _local_chart_doc_is_helm_hook(doc: dict[str, Any]) -> bool:
    metadata = doc.get("metadata")
    annotations = metadata.get("annotations") if isinstance(metadata, Mapping) else None
    if not isinstance(annotations, Mapping):
        return False
    include_static = str(
        annotations.get("nebius-cxcli.nebius.ai/include-local-render", "") or ""
    ).strip()
    if include_static.lower() in {"1", "true", "yes"}:
        return False
    return bool(str(annotations.get("helm.sh/hook", "") or "").strip())


def _is_kubernetes_manifest_doc(doc: object) -> bool:
    if not isinstance(doc, dict):
        return False
    return bool(str(doc.get("apiVersion") or "").strip() and str(doc.get("kind") or "").strip())


def _make_cert_manager_certificate_rotation_policy_explicit(doc: dict[str, Any]) -> None:
    if (
        doc.get("apiVersion") != _CERT_MANAGER_CERTIFICATE_API_VERSION
        or doc.get("kind") != "Certificate"
    ):
        return
    spec = doc.setdefault("spec", {})
    if not isinstance(spec, dict):
        return
    private_key = spec.get("privateKey")
    if private_key is None:
        private_key = {}
        spec["privateKey"] = private_key
    if not isinstance(private_key, dict):
        return
    if not str(private_key.get("rotationPolicy") or "").strip():
        private_key["rotationPolicy"] = _CERT_MANAGER_PRIVATE_KEY_ROTATION_POLICY


def _inject_local_chart_namespace(rendered: str, *, namespace: str) -> str:
    rendered_docs = [
        doc for doc in yaml.safe_load_all(rendered) if _is_kubernetes_manifest_doc(doc)
    ]
    docs = [doc for doc in rendered_docs if not _local_chart_doc_is_helm_hook(doc)]
    if not docs:
        return ""
    for doc in docs:
        _make_cert_manager_certificate_rotation_policy_explicit(doc)
        if not _local_chart_doc_needs_namespace(doc):
            continue
        metadata = doc.setdefault("metadata", {})
        if not isinstance(metadata, dict):
            continue
        if not str(metadata.get("namespace", "")).strip():
            metadata["namespace"] = namespace
    return _multi_doc_yaml(docs)


def _namespace_doc(name: str, *, labels: Mapping[str, str] | None = None) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {"name": name, **({"labels": dict(labels)} if labels else {})},
    }


def _configmap_doc(
    *,
    name: str,
    namespace: str,
    data: dict[str, str],
    labels: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": name,
            "namespace": namespace,
            **({"labels": dict(labels)} if labels else {}),
        },
        "data": data,
    }


def _github_tree_ref(repo: str) -> tuple[str, str, str] | None:
    token = repo.strip().rstrip("/")
    if not token:
        return None
    match = re.match(r"^https://github\.com/([^/]+)/([^/]+)/tree/([^/]+)/(.+)$", token)
    if not match:
        return None
    owner = match.group(1).strip()
    repository = match.group(2).strip()
    branch = match.group(3).strip()
    chart_path = match.group(4).strip()
    if not owner or not repository or not branch or not chart_path:
        return None
    return f"https://github.com/{owner}/{repository}.git", branch, chart_path


def _is_oci_repo(token: str) -> bool:
    return token.strip().lower().startswith("oci://")


def _oci_repo_url(chart_repo: str, chart_name: str) -> str:
    repo = chart_repo.strip().rstrip("/")
    if not repo:
        return repo
    chart = chart_name.strip().strip("/")
    if not chart:
        return repo
    repo_tail = repo.rsplit("/", maxsplit=1)[-1].strip().lower()
    if repo_tail != chart.lower():
        return repo
    parent = repo.rsplit("/", maxsplit=1)[0].rstrip("/")
    return parent or repo


def _resolve_flux_chart_source(*, chart_name: str, chart_repo: str) -> dict[str, str]:
    if chart_repo:
        github_tree = _github_tree_ref(chart_repo)
        if github_tree is None:
            if _is_oci_repo(chart_repo):
                return {
                    "kind": "helm_repository",
                    "chart_ref": chart_name,
                    "repo_url": _oci_repo_url(chart_repo, chart_name),
                    "repo_type": "oci",
                }
            return {
                "kind": "helm_repository",
                "chart_ref": chart_name,
                "repo_url": chart_repo,
                "repo_type": "default",
            }
        git_url, git_ref, chart_path = github_tree
        return {
            "kind": "git_repository",
            "chart_ref": chart_path,
            "repo_url": git_url,
            "repo_ref": git_ref,
        }

    github_tree = _github_tree_ref(chart_name)
    if github_tree is not None:
        git_url, git_ref, chart_path = github_tree
        return {
            "kind": "git_repository",
            "chart_ref": chart_path,
            "repo_url": git_url,
            "repo_ref": git_ref,
        }

    raise ValueError(
        "chart.repo is required for Helm repository charts, "
        "or use a GitHub tree URL as chart.repo/chart.name for standalone chart sources"
    )


def _local_chart_path_from_entry(entry: Any | None) -> str:
    if entry is None:
        return ""
    source = str(getattr(entry, "source", "") or "").strip()
    if not source or source.startswith(("git::", "http://", "https://", "oci://")):
        return ""
    from .compatibility_artifacts import frozen_local_chart

    if frozen_local_chart(source) is not None:
        return source
    chart_path = Path(source).expanduser()
    if chart_path.is_dir() and (chart_path / "Chart.yaml").exists():
        return str(chart_path)
    return ""


def _runtime_app_chart_name(
    *,
    chart_node: dict[str, Any],
    entry_id: str,
    configured_chart_name: str | None,
    local_chart_path: str = "",
) -> str:
    repo = str(chart_node.get("repo", "")).strip().rstrip("/")
    if not repo and local_chart_path:
        return local_chart_path
    if repo.startswith("oci://") and "/" in repo:
        repo_tail = repo.rsplit("/", maxsplit=1)[-1].strip()
        if configured_chart_name and repo_tail.lower() == configured_chart_name.lower():
            return repo_tail
        if repo_tail and not configured_chart_name:
            return repo_tail
    if configured_chart_name:
        return configured_chart_name
    return entry_id


def _file_slug(value: str) -> str:
    raw = str(value)
    if any(part in {".", ".."} for part in re.split(r"[\\/]+", raw)):
        raise ValueError(f"path component must not contain dot segments: {value!r}")
    slug = "".join(ch if ch.isalnum() or ch in "-." else "-" for ch in raw)
    if slug in {"", ".", ".."}:
        raise ValueError(f"path component did not produce a safe file name: {value!r}")
    return slug


def _assert_path_inside(base: Path, candidate: Path) -> None:
    base_path = base.resolve()
    candidate_path = candidate.resolve()
    try:
        candidate_path.relative_to(base_path)
    except ValueError as exc:
        raise ValueError(f"render path escapes {base}: {candidate}") from exc


def _nested_mapping(node: dict[str, Any], key: str) -> dict[str, Any]:
    value = node.get(key)
    if isinstance(value, dict):
        return value
    value = {}
    node[key] = value
    return value


def _enabled_infra_instance_ids(payload: Mapping[str, Any], component_id: str) -> tuple[str, ...]:
    infra_node = payload.get("infra")
    components = infra_node.get("components") if isinstance(infra_node, Mapping) else None
    if not isinstance(components, list):
        return ()
    ids: list[str] = []
    for row in components:
        if not isinstance(row, Mapping) or not bool(row.get("enabled", False)):
            continue
        if component_type_id(row) != component_id:
            continue
        instance_id = component_instance_id(row)
        if instance_id:
            ids.append(instance_id)
    return tuple(ids)


def _soperator_nfs_instance_id(
    payload: Mapping[str, Any],
    *,
    target_ref: str,
) -> str:
    return nfs_instance_id_for_target(payload, target_ref=target_ref)


def _object_storage_instance_id(payload: Mapping[str, Any], *, target_ref: str) -> str:
    instance_ids = _enabled_infra_instance_ids(payload, "object-storage")
    if not instance_ids:
        return ""
    if target_ref and target_ref in instance_ids:
        return target_ref
    if len(instance_ids) == 1:
        return instance_ids[0]
    return ""


def _component_output_or_missing(
    resolved_component_outputs: Mapping[str, Any],
    *,
    instance_id: str,
    output_name: str,
) -> Any:
    ref = component_output_ref(instance_id, output_name)
    return resolved_component_outputs.get(ref, _UNRESOLVED)


def _materialize_soperator_nfs_values(
    *,
    payload: Mapping[str, Any],
    chart_node: dict[str, Any],
    target_ref: str,
    resolved_component_outputs: Mapping[str, Any],
) -> None:
    if not target_ref:
        return
    nfs_instance_id = _soperator_nfs_instance_id(payload, target_ref=target_ref)
    if not nfs_instance_id:
        return

    values = _nested_mapping(chart_node, "values")
    external_nfs = _nested_mapping(values, "externalNfs")
    explicitly_disabled = external_nfs.get("enabled") is False
    if explicitly_disabled:
        return

    existing_server = str(external_nfs.get("server", "") or "").strip()
    existing_path = str(external_nfs.get("path", "") or "").strip()
    server = existing_server or _component_output_or_missing(
        resolved_component_outputs,
        instance_id=nfs_instance_id,
        output_name="server_ip",
    )
    export_path = existing_path or _component_output_or_missing(
        resolved_component_outputs,
        instance_id=nfs_instance_id,
        output_name="export_path",
    )

    if server is _UNRESOLVED or export_path is _UNRESOLVED:
        if external_nfs.get("enabled") is True:
            missing = []
            if server is _UNRESOLVED:
                missing.append(component_output_ref(nfs_instance_id, "server_ip"))
            if export_path is _UNRESOLVED:
                missing.append(component_output_ref(nfs_instance_id, "export_path"))
            raise ValueError(
                "apps chart 'soperator' externalNfs binding requires Terraform output(s) "
                f"{', '.join(missing)}. Run `deploy`, or rerun `render` after Terraform state exists."
            )
        return

    external_nfs["enabled"] = True
    external_nfs.setdefault("server", server)
    external_nfs.setdefault("path", export_path)


def _coerce_mount_options(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    token = str(value or "").strip()
    return [token] if token else []


def _materialize_nfs_csi_storage_class_values(
    *,
    payload: Mapping[str, Any],
    chart_node: dict[str, Any],
    target_ref: str,
    resolved_component_outputs: Mapping[str, Any],
) -> None:
    if not target_ref:
        return
    nfs_instance_id = nfs_instance_id_for_target(payload, target_ref=target_ref)
    values = _nested_mapping(chart_node, "values")
    storage_class = _nested_mapping(values, "storageClass")
    if storage_class.get("create") is False:
        return
    if not nfs_instance_id:
        if storage_class.get("create") is True:
            raise ValueError(
                "apps chart 'csi-driver-nfs' StorageClass binding requires one enabled "
                "infra:nfs component for this MK8s target"
            )
        return

    parameters = _nested_mapping(storage_class, "parameters")
    existing_server = str(parameters.get("server", "") or "").strip()
    existing_share = str(parameters.get("share", "") or "").strip()
    server = existing_server or _component_output_or_missing(
        resolved_component_outputs,
        instance_id=nfs_instance_id,
        output_name="server_ip",
    )
    share = existing_share or _component_output_or_missing(
        resolved_component_outputs,
        instance_id=nfs_instance_id,
        output_name="export_path",
    )

    existing_mount_options = _coerce_mount_options(storage_class.get("mountOptions"))
    mount_options: Any
    if existing_mount_options:
        mount_options = existing_mount_options
    else:
        mount_options = _component_output_or_missing(
            resolved_component_outputs,
            instance_id=nfs_instance_id,
            output_name="mount_options",
        )

    missing: list[str] = []
    if server is _UNRESOLVED:
        missing.append(component_output_ref(nfs_instance_id, "server_ip"))
    if share is _UNRESOLVED:
        missing.append(component_output_ref(nfs_instance_id, "export_path"))
    if mount_options is _UNRESOLVED:
        missing.append(component_output_ref(nfs_instance_id, "mount_options"))
    if missing:
        if storage_class.get("create") is True:
            raise ValueError(
                "apps chart 'csi-driver-nfs' StorageClass binding requires Terraform output(s) "
                f"{', '.join(missing)}. Run `deploy`, or rerun `render` after Terraform state exists."
            )
        return

    storage_class["create"] = True
    parameters.setdefault("server", server)
    parameters.setdefault("share", share)
    if not existing_mount_options:
        normalized_mount_options = _coerce_mount_options(mount_options)
        if normalized_mount_options:
            storage_class["mountOptions"] = normalized_mount_options


def _materialize_soperator_backup_values(
    *,
    payload: Mapping[str, Any],
    chart_node: dict[str, Any],
    target_ref: str,
    resolved_component_outputs: Mapping[str, Any],
) -> None:
    values = _nested_mapping(chart_node, "values")
    backup_config = values.get("soperator-backup-config")
    if not isinstance(backup_config, dict) or backup_config.get("enabled") is not True:
        return

    bucket = _nested_mapping(backup_config, "bucket")
    existing_name = str(bucket.get("name", "") or "").strip()
    existing_endpoint = str(bucket.get("endpoint", "") or "").strip()
    if existing_name and existing_endpoint:
        return

    object_storage_instance_id = _object_storage_instance_id(payload, target_ref=target_ref)
    if not object_storage_instance_id:
        raise ValueError(
            "apps chart 'soperator' values.soperator-backup-config.enabled requires one enabled "
            "infra:object-storage component, or explicit values.soperator-backup-config.bucket.*"
        )

    bucket_name = existing_name or _component_output_or_missing(
        resolved_component_outputs,
        instance_id=object_storage_instance_id,
        output_name="bucket_name",
    )
    bucket_endpoint = existing_endpoint or _component_output_or_missing(
        resolved_component_outputs,
        instance_id=object_storage_instance_id,
        output_name="bucket_endpoint",
    )
    missing: list[str] = []
    if bucket_name is _UNRESOLVED:
        missing.append(component_output_ref(object_storage_instance_id, "bucket_name"))
    if bucket_endpoint is _UNRESOLVED:
        missing.append(component_output_ref(object_storage_instance_id, "bucket_endpoint"))
    if missing:
        raise ValueError(
            "apps chart 'soperator' values.soperator-backup-config.enabled requires "
            f"Terraform-derived output(s) {', '.join(missing)}. Run `deploy`, or rerun `render` "
            "after Terraform state exists."
        )

    bucket.setdefault("name", bucket_name)
    bucket.setdefault("endpoint", bucket_endpoint)


def _soperator_target_cluster_id(
    *,
    payload: Mapping[str, Any],
    target_ref: str,
    resolved_component_outputs: Mapping[str, Any],
) -> str:
    targets = cluster_rows(payload)
    if isinstance(targets, list):
        for row in targets:
            if not isinstance(row, Mapping):
                continue
            if component_instance_id(row) != target_ref:
                continue
            cluster_id = str(row.get("cluster_id") or "").strip()
            if cluster_id:
                return cluster_id
    infra = payload.get("infra")
    components = infra.get("components") if isinstance(infra, Mapping) else None
    entries = component_entry_lookup()
    if isinstance(components, list):
        for row in components:
            if not isinstance(row, Mapping) or component_instance_id(row) != target_ref:
                continue
            entry = entries.get(component_type_id(row))
            handoff = getattr(entry, "handoff", None) if entry is not None else None
            output_name = str(getattr(handoff, "cluster_id_output_name", "") or "").strip()
            if not output_name:
                continue
            source_ref = component_output_ref(target_ref, output_name)
            cluster_id = str(resolved_component_outputs.get(source_ref) or "").strip()
            if cluster_id:
                return cluster_id
    # Initial rendering happens before Terraform has created a managed cluster.
    # Keep the graph stable; the standard post-Terraform refresh replaces this
    # exact target identity with the immutable Nebius cluster ID before apply.
    return target_ref


def _materialize_soperator_observability_values(
    *,
    payload: Mapping[str, Any],
    values: dict[str, Any],
    target_ref: str,
    release: str,
    resolved_component_outputs: Mapping[str, Any],
) -> None:
    observability = values.get("observability")
    if not isinstance(observability, dict):
        raise ValueError("Soperator values.observability must be a mapping")
    if observability.get("enabled") is False:
        return
    client_info = payload.get("client_info")
    nebius = client_info.get("nebius") if isinstance(client_info, Mapping) else None
    project_id = str(nebius.get("project_id") if isinstance(nebius, Mapping) else "").strip()
    tenant_id = str(nebius.get("tenant_id") if isinstance(nebius, Mapping) else "").strip()
    region = str(nebius.get("region_id") if isinstance(nebius, Mapping) else "").strip()
    if not project_id or not tenant_id or not region:
        raise ValueError(
            "Soperator direct-upstream observability requires client_info.nebius "
            "tenant_id, project_id, and region_id"
        )
    cluster_id = _soperator_target_cluster_id(
        payload=payload,
        target_ref=target_ref,
        resolved_component_outputs=resolved_component_outputs,
    )
    if not cluster_id:
        raise ValueError(
            "Soperator direct-upstream observability requires a target cluster identity"
        )
    normalized_release = str(release or "").strip()
    if not normalized_release:
        raise ValueError("Soperator direct-upstream observability requires an exact release")
    cluster_name = str(values.get("clusterName") or "soperator").strip() or "soperator"
    observability.update(
        {
            "clusterName": cluster_name,
            "clusterId": cluster_id,
            "publicEndpointTokenKind": "secret",
            "logsProjectId": project_id,
            "metricsProjectId": project_id,
            "projectId": project_id,
            "region": region,
        }
    )
    opentelemetry = observability.setdefault("opentelemetry", {})
    if not isinstance(opentelemetry, dict):
        raise ValueError("Soperator values.observability.opentelemetry must be a mapping")
    opentelemetry["publicEndpoint"] = f"dns:///write.logging.{region}.nebius.cloud.:443"
    vm_stack = observability.setdefault("vmStack", {})
    if not isinstance(vm_stack, dict):
        raise ValueError("Soperator values.observability.vmStack must be a mapping")
    tsa_token = vm_stack.setdefault("tsaToken", {})
    if not isinstance(tsa_token, dict):
        raise ValueError("Soperator values.observability.vmStack.tsaToken must be a mapping")
    writer = tsa_token.setdefault("writer", {})
    if not isinstance(writer, dict):
        raise ValueError("Soperator values.observability.vmStack.tsaToken.writer must be a mapping")
    writer.update(
        {
            "source": "imds",
            "namespaces": list(
                dict.fromkeys(
                    [
                        str(vm_stack.get("namespace") or "monitoring-system"),
                        str(opentelemetry.get("namespace") or "logs-system"),
                    ]
                )
            ),
        }
    )
    vm_values = vm_stack.setdefault("values", {})
    if not isinstance(vm_values, dict):
        raise ValueError("Soperator values.observability.vmStack.values must be a mapping")
    vmagent = vm_values.setdefault("vmagent", {})
    if not isinstance(vmagent, dict):
        raise ValueError("Soperator values.observability.vmStack.values.vmagent must be a mapping")
    vmagent_spec = vmagent.setdefault("spec", {})
    if not isinstance(vmagent_spec, dict):
        raise ValueError(
            "Soperator values.observability.vmStack.values.vmagent.spec must be a mapping"
        )
    from .soperator_vmagent import materialize_vmagent_queues

    materialize_vmagent_queues(values)
    external_labels = vmagent_spec.setdefault("externalLabels", {})
    if not isinstance(external_labels, dict):
        raise ValueError("Soperator vmagent externalLabels must be a mapping")
    external_labels.update(
        {
            "iam_tenant_id": tenant_id,
            "iam_project_id": project_id,
            "mk8s_cluster_id": cluster_id,
            "soperator_release": normalized_release,
        }
    )
    values["observability"] = observability


def _registered_source_release_is_handoff(
    payload: Mapping[str, Any],
    *,
    target_ref: str,
    release: str,
) -> bool:
    registration = (soperator_row(payload, target_ref) or {}).get("registration")
    return bool(
        isinstance(registration, Mapping)
        and str(registration.get("source_version") or "").strip() == release
        and soperator_registration_is_accepted(payload, target_ref=target_ref)
    )


def _configured_app_release_specs(
    config: Any,
    *,
    component_output_values: dict[str, Any] | None = None,
    ordinary_only: bool = False,
) -> list[dict[str, Any]]:
    payload = to_plain_data(config)
    if not isinstance(payload, dict):
        return []

    # All renderer callers (including frozen-bundle refreshes) must receive the
    # same generated DB/Secret binding. Materialize a private copy, never source.
    materialize_observability_app_values(payload)

    specs: list[dict[str, Any]] = []
    resolved_component_outputs = component_output_values or {}
    entry_by_id = {entry.id: entry for entry in component_entries("apps")}
    all_entry_by_id = component_entry_lookup()
    cluster_target_refs = set(enabled_cluster_target_refs(payload))
    apps_node = payload.get("apps")
    if isinstance(apps_node, dict):
        dynamic_charts = apps_node.get("charts")
        if isinstance(dynamic_charts, list):
            for raw_chart in dynamic_charts:
                if not isinstance(raw_chart, dict):
                    continue
                entry_id = str(raw_chart.get("id", "")).strip().lower()
                if ordinary_only and entry_id == SOPERATOR_APP_ID:
                    continue
                if not entry_id or not bool(raw_chart.get("enabled", False)):
                    continue
                entry = entry_by_id.get(entry_id)
                if entry_id == SOPERATOR_APP_ID:
                    entry = soperator_install_entry(
                        str(raw_chart.get("version", "") or "").strip(),
                        chart_repo=str(raw_chart.get("repo") or ""),
                    )
                chart_node = dict(raw_chart)
                instance_id = str(chart_node.get("instance_id", entry_id)).strip() or entry_id
                target_ref = app_chart_target_ref(chart_node)
                if cluster_target_refs:
                    if not target_ref and instance_id in cluster_target_refs:
                        target_ref = instance_id
                    if not target_ref:
                        raise ValueError(
                            f"apps.charts[{instance_id}].instance_id must reference one of the enabled cluster targets"
                        )
                    if target_ref not in cluster_target_refs:
                        available = ", ".join(sorted(cluster_target_refs))
                        raise ValueError(
                            f"apps.charts[{instance_id}].instance_id must reference one of the enabled cluster targets: {available}"
                        )
                else:
                    target_ref = ""
                if entry is not None and entry.defaults:
                    chart_node = resolve_component_defaults(
                        payload=payload,
                        component_node=chart_node,
                        entry=entry,
                        preserve_existing_literal=True,
                        preserve_existing_shared=False,
                        include_shared=False,
                    )
                if entry_id == SOPERATOR_APP_ID and _registered_source_release_is_handoff(
                    payload,
                    target_ref=target_ref,
                    release=str(chart_node.get("version") or "").strip(),
                ):
                    # Registration renders only the external-cluster handoff. The
                    # upgrade planner owns the first target release graph after it
                    # changes the chart version to the separately frozen target.
                    continue

                soperator_requested_values = (
                    copy.deepcopy(chart_node.get("values") or {})
                    if entry_id == SOPERATOR_APP_ID
                    else None
                )
                if entry is not None and entry.input_bindings:
                    conflicts = input_binding_conflicts(chart_node, entry)
                    if conflicts:
                        target_path, source_ref = conflicts[0]
                        raise ValueError(
                            f"apps chart '{entry_id}' field '{target_path}' is managed by component input "
                            f"binding '{source_ref}' and must not be set explicitly"
                        )
                    for binding in entry.input_bindings:
                        declared_source_ref = component_input_binding_ref(binding)
                        source_entry = all_entry_by_id.get(binding.source_component_id)
                        if source_entry is None:
                            raise ValueError(
                                f"apps chart '{entry_id}' input binding '{binding.target_path}' references "
                                f"unknown component '{binding.source_component_id}'"
                            )
                        source_output = output_lookup(source_entry).get(binding.source_output_name)
                        if source_output is None:
                            raise ValueError(
                                f"apps chart '{entry_id}' input binding '{binding.target_path}' references "
                                f"undeclared output '{declared_source_ref}'"
                            )
                        _resolved_source_entry, resolved_source_row, source_instance_id = (
                            resolve_input_binding_source(payload, binding=binding)
                        )
                        source_ref = (
                            component_output_ref(source_instance_id, binding.source_output_name)
                            if source_instance_id
                            else declared_source_ref
                        )

                        static_value = resolve_component_output_value(
                            payload,
                            component_id=binding.source_component_id,
                            output_name=binding.source_output_name,
                            instance_id=source_instance_id or binding.source_instance_id,
                        )
                        if static_value is not _UNRESOLVED:
                            set_component_path(chart_node, binding.target_path, static_value)
                            continue

                        if source_output.kind != "terraform_output":
                            raise ValueError(
                                f"apps chart '{entry_id}' input binding '{binding.target_path}' could not "
                                f"resolve output '{source_ref}' from the current config payload"
                            )
                        if source_ref not in resolved_component_outputs:
                            raise ValueError(
                                f"apps chart '{entry_id}' input binding '{binding.target_path}' requires "
                                f"Terraform-derived output '{source_ref}', but that value is not available yet. "
                                "Run `deploy`, or rerun `render` after Terraform state exists."
                            )
                        set_component_path(
                            chart_node,
                            binding.target_path,
                            resolved_component_outputs[source_ref],
                        )

                if entry_id == "soperator":
                    _materialize_soperator_nfs_values(
                        payload=payload,
                        chart_node=chart_node,
                        target_ref=target_ref,
                        resolved_component_outputs=resolved_component_outputs,
                    )
                    _materialize_soperator_backup_values(
                        payload=payload,
                        chart_node=chart_node,
                        target_ref=target_ref,
                        resolved_component_outputs=resolved_component_outputs,
                    )
                if entry_id == NFS_CSI_APP_ID:
                    _materialize_nfs_csi_storage_class_values(
                        payload=payload,
                        chart_node=chart_node,
                        target_ref=target_ref,
                        resolved_component_outputs=resolved_component_outputs,
                    )

                values_node = chart_node.get("values", {})
                if values_node is None:
                    values_node = {}
                if not isinstance(values_node, dict):
                    raise ValueError(
                        f"apps.charts[{entry_id}].values must be a mapping for enabled chart '{entry_id}'"
                    )

                chart_repo = str(chart_node.get("repo", "")).strip()
                local_chart_path = _local_chart_path_from_entry(entry)
                chart_name = _runtime_app_chart_name(
                    chart_node=chart_node,
                    entry_id=entry_id,
                    configured_chart_name=component_entry_chart_name(entry),
                    local_chart_path=local_chart_path,
                )
                chart_version = str(chart_node.get("version", "")).strip()
                if not chart_repo and not local_chart_path:
                    raise ValueError(
                        f"apps.charts[{entry_id}].repo is required for enabled chart '{entry_id}'"
                    )
                if local_chart_path and not chart_repo:
                    source_kind = "local_chart"
                    chart_ref = local_chart_path
                    source_url = ""
                    source_ref = ""
                    source_repo_type = "local"
                else:
                    source = _resolve_flux_chart_source(
                        chart_name=chart_name,
                        chart_repo=chart_repo,
                    )
                    source_kind = source["kind"]
                    chart_ref = source["chart_ref"]
                    source_url = source["repo_url"]
                    source_ref = source.get("repo_ref", "")
                    source_repo_type = source.get("repo_type", "default")
                if source_kind == "helm_repository" and not chart_version:
                    raise ValueError(
                        f"apps.charts[{entry_id}].version is required for enabled chart '{entry_id}'"
                    )
                if source_kind == "helm_repository":
                    try:
                        chart_version = exact_helm_chart_version(chart_version)
                    except ValueError as exc:
                        raise ValueError(f"apps.charts[{entry_id}].version: {exc}") from None

                soperator_upstream_values: dict[str, Any] | None = None
                soperator_adapter_docs: list[dict[str, Any]] | None = None
                soperator_post_flux_docs: list[dict[str, Any]] | None = None
                soperator_umbrella_digest = ""
                soperator_umbrella_oci_url = ""
                soperator_graph_docs: list[dict[str, Any]] | None = None
                soperator_release_snapshot: SoperatorReleaseSnapshot | None = None
                if entry_id == SOPERATOR_APP_ID:
                    frozen = current_frozen_soperator_release(chart_version, target_ref=target_ref)
                    if frozen is None:
                        frozen = freeze_soperator_release(
                            chart_version,
                            request=SoperatorArtifactRequest.deployment(
                                target_ref,
                                soperator_requested_values or {},
                                payload=payload,
                                post_render_patches=tuple(
                                    chart_node.get("post_render_patches") or ()
                                ),
                            ),
                        )
                    release_snapshot = frozen.snapshot
                    if release_snapshot.release != chart_version:
                        raise ValueError("resolved Soperator release differs from config.yaml")
                    if (
                        chart_repo.rstrip("/") != release_snapshot.chart_oci_url("umbrella")
                        or chart_name != SOPERATOR_UPSTREAM_UMBRELLA_CHART
                    ):
                        raise ValueError(
                            "Soperator must use the frozen official upstream umbrella OCI repository"
                        )
                    soperator_release_snapshot = release_snapshot
                    from .soperator_values import with_frozen_observability

                    values_node = with_frozen_observability(values_node, frozen)
                    _materialize_soperator_observability_values(
                        payload=payload,
                        values=values_node,
                        target_ref=target_ref,
                        release=chart_version,
                        resolved_component_outputs=resolved_component_outputs,
                    )
                    soperator_upstream_values, _ = compile_upstream_soperator_values(
                        values_node,
                        release=release_snapshot,
                    )
                    from .soperator_observability_routing import bind_routing

                    bind_routing(payload, target_ref, soperator_upstream_values)
                    soperator_upstream_values = bind_checks_login(
                        soperator_upstream_values, Path(frozen.source.source_dir)
                    )
                    if soperator_upstream_values.get("cxcliDiagnostics"):
                        from .soperator_checks_preflight import _preflight_soperator_checks

                        _preflight_soperator_checks(
                            soperator_upstream_values,
                            source_dir=Path(frozen.source.source_dir),
                            installing=True,
                        )
                    soperator_adapter_docs, _ = render_soperator_adapter_documents(
                        values_node,
                        release=release_snapshot,
                    )
                    if soperator_monitoring_dashboards_require_post_flux(
                        values_node,
                        release=release_snapshot,
                    ):
                        frozen_source = frozen.source
                        source_dir = str(frozen_source.source_dir or "").strip()
                        if not source_dir:
                            raise ValueError(
                                "the frozen Soperator source is required for dashboard delivery"
                            )
                        soperator_post_flux_docs = render_soperator_monitoring_dashboard_documents(
                            values_node,
                            release=release_snapshot,
                            source_root=Path(source_dir),
                        )
                    else:
                        require_reviewed_soperator_monitoring_dashboards(
                            values_node,
                            release=release_snapshot,
                            source_root=Path(frozen.source.source_dir),
                        )
                        soperator_post_flux_docs = []
                    from .soperator_release_graph import render_soperator_release_graph

                    telemetry_patches: list[dict[str, Any]] = []
                    selected_graph = render_soperator_release_graph(
                        release_snapshot,
                        Path(frozen.source.source_dir),
                        soperator_upstream_values,
                        telemetry_patches=telemetry_patches,
                        post_render_patches=tuple(chart_node.get("post_render_patches") or ()),
                    )
                    from .soperator_release_artifacts import verify_soperator_release_artifacts

                    verify_soperator_release_artifacts(
                        release_snapshot,
                        frozen.source,
                        values=soperator_upstream_values,
                        adapter_documents=soperator_adapter_docs,
                        post_render_patches=tuple(chart_node.get("post_render_patches") or ()),
                    )
                    soperator_graph_docs = render_soperator_flux_graph_documents(
                        release_snapshot,
                        soperator_upstream_values,
                        release_graph=selected_graph,
                        adapter_documents=soperator_adapter_docs,
                    )
                    graph_patches = soperator_graph_post_render_patches(
                        release_snapshot,
                        soperator_upstream_values,
                        release_graph=selected_graph,
                        adapter_documents=soperator_adapter_docs,
                    )
                    existing_patches = list(chart_node.get("post_render_patches") or [])
                    chart_node["post_render_patches"] = [
                        *existing_patches,
                        *telemetry_patches,
                        *graph_patches,
                    ]
                    soperator_umbrella_digest = release_snapshot.umbrella.digest
                    soperator_umbrella_oci_url = chart_repo
                    chart_values = soperator_upstream_values
                else:
                    chart_values = values_node

                if entry_id == "grafana":
                    from .observability_routing import target_settings

                    if target_settings(payload, target_ref):
                        # Remote catalog dashboards assume Nebius-specific labels and
                        # query languages. Explicit imports keep their typed mappings.
                        chart_values.pop("dashboards", None)

                if chart_node.get("dashboard_imports"):
                    from .grafana_project import exclude_linked_catalog_dashboards

                    exclude_linked_catalog_dashboards(chart_values, chart_node)

                namespace = str(chart_node.get("namespace", "")).strip()
                if not namespace:
                    raise ValueError(
                        f"apps.charts[{entry_id}].namespace is required for enabled chart '{entry_id}'"
                    )
                release_name = str(chart_node.get("release-name", entry_id)).strip() or entry_id
                repo_name_default = f"helm-{_file_slug(entry_id)}"
                repo_name = repo_name_default
                interval = "5m"
                scope = str(chart_node.get("group", "")).strip().lower() or "workloads"
                release_timeout = (
                    str(entry.default_release_timeout or "").strip() if entry is not None else ""
                )

                specs.append(
                    {
                        "scope": scope,
                        "entry_id": entry_id,
                        "instance_id": instance_id,
                        "target_ref": target_ref,
                        "release_name": release_name,
                        "namespace": namespace,
                        "source_name": repo_name,
                        "source_kind": source_kind,
                        "source_url": source_url,
                        "source_ref": source_ref,
                        "source_repo_type": source_repo_type,
                        "chart_ref": chart_ref,
                        "chart_version": chart_version if source_kind == "helm_repository" else "",
                        "interval": interval,
                        "timeout": release_timeout,
                        "values": chart_values,
                        **(
                            {
                                "grafana_owner": hashlib.sha256(
                                    json.dumps(
                                        [to_plain_data(config).get("client_info", {}), target_ref],
                                        sort_keys=True,
                                    ).encode()
                                ).hexdigest()
                            }
                            if entry_id in {_grafana_app_id(), database_component_id()}
                            else {}
                        ),
                        **(
                            {"dashboard_imports": chart_node["dashboard_imports"]}
                            if chart_node.get("dashboard_imports")
                            else {}
                        ),
                        "soperator_upstream_values": soperator_upstream_values,
                        "soperator_adapter_docs": soperator_adapter_docs,
                        "soperator_post_flux_docs": soperator_post_flux_docs,
                        "soperator_graph_docs": soperator_graph_docs,
                        "soperator_umbrella_digest": soperator_umbrella_digest,
                        "soperator_umbrella_oci_url": soperator_umbrella_oci_url,
                        "soperator_release_snapshot": soperator_release_snapshot,
                        "post_render_patches": chart_node.get("post_render_patches") or [],
                        "depends_on": [],
                        "install_after": tuple(entry.default_release_install_after or ())
                        if entry is not None
                        else (),
                        "drift_detection": (
                            entry.default_release_drift_detection if entry is not None else None
                        ),
                    }
                )
    dependency_map = mk8s_gpu_flux_release_dependencies(
        payload,
        release_entry_ids={
            str(item.get("entry_id", "")).strip()
            for item in specs
            if str(item.get("entry_id", "")).strip()
        },
    )
    specs_by_target_and_entry_id: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in specs:
        entry_id = str(item.get("entry_id", "")).strip()
        if not entry_id:
            continue
        key = (str(item.get("target_ref", "")).strip(), entry_id)
        specs_by_target_and_entry_id.setdefault(key, []).append(item)
    post_render_patch_map = mk8s_gpu_flux_release_post_render_patches(
        payload,
        release_entry_ids={
            str(item.get("entry_id", "")).strip()
            for item in specs
            if str(item.get("entry_id", "")).strip()
        },
    )
    for release in specs:
        entry_id = str(release.get("entry_id", "")).strip()
        if not entry_id:
            continue
        target_ref = str(release.get("target_ref", "")).strip()
        dependency_ids = tuple(
            dict.fromkeys(
                tuple(release.get("install_after") or ()) + tuple(dependency_map.get(entry_id, ()))
            )
        )
        depends_on: list[dict[str, str]] = []
        for dependency_id in dependency_ids:
            for dependency in specs_by_target_and_entry_id.get((target_ref, dependency_id), ()):
                depends_on.append(
                    {
                        "name": str(dependency["release_name"]),
                        "namespace": str(dependency["namespace"]),
                    }
                )
        if depends_on:
            release["depends_on"] = depends_on
        patches = list(release.get("post_render_patches") or [])
        patches.extend(post_render_patch_map.get((target_ref, entry_id)) or ())
        from .observability_collectors import COLLECTORS, inactive_patches, owned_signals
        from .observability_routing import collector_owners, target_settings

        if (
            entry_id in COLLECTORS
            and target_ref not in soperator_target_refs(payload)
            and target_settings(payload, target_ref)
        ):
            signals = owned_signals(entry_id, collector_owners(payload, target_ref))
            release["telemetry_signals"] = ",".join(signals)
            if not signals:
                patches.extend(inactive_patches(entry_id))
        if entry_id == database_component_id():
            patches.append(database_readiness_patch(str(release["release_name"])))
        from .nsight import APP_TOOLS, validate_viewer_values, viewer_patches

        if entry_id in APP_TOOLS:
            from .nsight import CHART_NAME, CHART_REPOSITORY, CHART_VERSION, namespace_name
            from .nsight import release_name as validate_nsight_release_name

            if (
                release["chart_version"] != CHART_VERSION
                or release["source_url"] != CHART_REPOSITORY
                or release["chart_ref"] != CHART_NAME
            ):
                raise ValueError("Nsight viewers require the reviewed official chart 2026.4.1")
            namespace_name(release["namespace"])
            validate_nsight_release_name(release["release_name"])
            validate_viewer_values(entry_id, release["values"])
            patches.extend(viewer_patches(str(release["release_name"]), tool=APP_TOOLS[entry_id]))
            from .nsight_profiling import soperator_viewer_gate

            patches.extend(soperator_viewer_gate(payload, target_ref=target_ref, release=release))
            release["disable_hooks"] = True
        if patches:
            release["post_render_patches"] = [dict(item) for item in patches]
    return specs


def _helm_release_doc(
    *,
    release_name: str,
    namespace: str,
    source_name: str,
    source_kind: str,
    chart_ref: str,
    chart_version: str | None,
    interval: str,
    timeout: str | None,
    values: dict[str, Any],
    depends_on: list[dict[str, str]] | None = None,
    post_render_patches: list[dict[str, Any]] | None = None,
    disable_wait: bool = False,
    disable_hooks: bool = False,
    drift_detection: str | None = None,
    labels: Mapping[str, str] | None = None,
    annotations: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    if source_kind == "OCIRepository":
        source: dict[str, Any] = {
            "chartRef": {
                "kind": source_kind,
                "name": source_name,
                "namespace": "flux-system",
            }
        }
    else:
        chart_spec: dict[str, Any] = {
            "chart": chart_ref,
            "sourceRef": {
                "kind": source_kind,
                "name": source_name,
                "namespace": "flux-system",
            },
        }
        if chart_version:
            chart_spec["version"] = chart_version
        source = {"chart": {"spec": chart_spec}}
    spec: dict[str, Any] = {
        "interval": interval,
        **source,
        "install": {"createNamespace": True},
        "values": values,
    }
    if disable_wait:
        spec["install"]["disableWait"] = True
        spec["upgrade"] = {"disableWait": True}
    if disable_hooks:
        for action in ("install", "upgrade", "uninstall"):
            spec.setdefault(action, {})["disableHooks"] = True
    if timeout:
        spec["timeout"] = timeout
    if drift_detection:
        # Without this, Flux only reconciles the release itself: an object the
        # chart created can be deleted or edited in the cluster and stay that way.
        spec["driftDetection"] = {"mode": drift_detection}
    if depends_on:
        spec["dependsOn"] = depends_on
    if post_render_patches:
        spec["postRenderers"] = [
            {
                "kustomize": {
                    "patches": [
                        {
                            "target": dict(item.get("target", {}))
                            if isinstance(item.get("target"), dict)
                            else {},
                            "patch": str(item.get("patch", "")).strip(),
                        }
                        for item in post_render_patches
                        if str(item.get("patch", "")).strip()
                    ]
                }
            }
        ]
    return {
        "apiVersion": "helm.toolkit.fluxcd.io/v2",
        "kind": "HelmRelease",
        "metadata": {
            "name": release_name,
            "namespace": namespace,
            **({"labels": dict(labels)} if labels else {}),
            **({"annotations": dict(annotations)} if annotations else {}),
        },
        "spec": spec,
    }


def _release_has_managed_mysterybox_external_secret(values: Mapping[str, Any]) -> bool:
    extra_objects = values.get("extraObjects")
    if not isinstance(extra_objects, list):
        return False
    for item in extra_objects:
        if not isinstance(item, dict):
            continue
        if item.get("kind") != "ExternalSecret":
            continue
        metadata = item.get("metadata")
        if not isinstance(metadata, dict):
            continue
        labels = metadata.get("labels")
        if not isinstance(labels, dict):
            continue
        if labels.get(MYSTERYBOX_ESO_MANAGED_LABEL) == MYSTERYBOX_ESO_MANAGED_VALUE:
            return True
    return False


def _pretty_dashboard_json(raw_json: str) -> str:
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError:
        return raw_json.rstrip() + "\n"
    return json.dumps(payload, indent=2, sort_keys=False) + "\n"


def _dashboard_file_name(dashboard_name: str) -> str:
    return f"{_file_slug(dashboard_name)}.json"


def _target_dashboard_dir_name(target_ref: str) -> str:
    return _file_slug(target_ref) if target_ref else "current-cluster"


def _externalize_dashboard_json_values(
    state: _FluxRenderState,
    *,
    release: dict[str, Any],
) -> None:
    values = release.get("values")
    if not isinstance(values, dict):
        return
    dashboards = values.get("dashboards")
    if not isinstance(dashboards, dict):
        return

    release_name = str(release["release_name"])
    namespace = str(release["namespace"])
    target_ref = str(release.get("target_ref", "")).strip()
    target_dir = _target_dashboard_dir_name(target_ref)
    next_dashboards = copy.deepcopy(dashboards)
    dashboards_config_maps = copy.deepcopy(values.get("dashboardsConfigMaps") or {})
    if not isinstance(dashboards_config_maps, dict):
        dashboards_config_maps = {}

    for folder, folder_dashboards in list(dashboards.items()):
        if not isinstance(folder_dashboards, dict):
            continue
        folder_key = str(folder)
        configmap_data: dict[str, str] = {}
        next_folder = copy.deepcopy(next_dashboards.get(folder, {}))
        if not isinstance(next_folder, dict):
            next_folder = {}
        for dashboard_name, dashboard_spec in list(folder_dashboards.items()):
            if not isinstance(dashboard_spec, dict) or "json" not in dashboard_spec:
                continue
            dashboard_json = _pretty_dashboard_json(str(dashboard_spec.get("json") or ""))
            file_name = _dashboard_file_name(str(dashboard_name))
            dashboard_path = (
                state.paths.generated_dir
                / "grafana_dashboards"
                / target_dir
                / _file_slug(folder_key)
                / file_name
            )
            _assert_path_inside(state.paths.generated_dir, dashboard_path)
            _write_text(dashboard_path, dashboard_json)
            state.files.append(dashboard_path)
            configmap_data[file_name] = dashboard_json
            next_folder.pop(dashboard_name, None)

        if not configmap_data:
            continue
        configmap_name = _file_slug(f"{release_name}-{folder_key}-dashboards")
        dashboards_config_maps[folder_key] = configmap_name
        configmap_file = Path(
            f"configmap-{_file_slug(release_name)}-{_file_slug(folder_key)}-dashboards.yaml"
        )
        state.write_doc(
            configmap_file,
            _configmap_doc(
                name=configmap_name,
                namespace=namespace,
                data=configmap_data,
            ),
        )
        if next_folder:
            next_dashboards[folder] = next_folder
        else:
            next_dashboards.pop(folder, None)

    if dashboards_config_maps:
        values["dashboardsConfigMaps"] = dashboards_config_maps
    if next_dashboards:
        values["dashboards"] = next_dashboards
    else:
        values.pop("dashboards", None)


@dataclass
class _FluxRenderState:
    paths: ProjectPaths
    frozen_dashboard_inputs: bool = False
    files: list[Path] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)
    repositories: list[dict[str, Any]] = field(default_factory=list)
    seen_repo_names: set[str] = field(default_factory=set)
    seen_namespaces: set[str] = field(default_factory=set)

    def add_repository_doc(self, *, repo_name: str, doc: dict[str, Any]) -> None:
        if repo_name in self.seen_repo_names:
            return
        self.repositories.append(doc)
        self.seen_repo_names.add(repo_name)

    def ensure_namespace(self, namespace: str, *, labels: Mapping[str, str] | None = None) -> None:
        normalized = namespace.strip()
        if not normalized or normalized in self.seen_namespaces:
            return
        namespace_file = Path(f"namespace-{_file_slug(normalized)}.yaml")
        absolute_file = self.paths.flux_dir / namespace_file
        _write_text(
            absolute_file,
            _dump_yaml(_namespace_doc(normalized, labels=labels)),
        )
        self.files.append(absolute_file)
        self.resources.append(f"./{namespace_file.as_posix()}")
        self.seen_namespaces.add(normalized)

    def write_doc(self, relative_file: Path, doc: dict[str, Any]) -> None:
        absolute_file = self.paths.flux_dir / relative_file
        _write_text(absolute_file, _dump_yaml(doc))
        self.files.append(absolute_file)
        self.resources.append(f"./{relative_file.as_posix()}")

    def write_raw_resource(self, relative_file: Path, content: str) -> None:
        absolute_file = self.paths.flux_dir / relative_file
        _write_text(absolute_file, content)
        self.files.append(absolute_file)
        self.resources.append(f"./{relative_file.as_posix()}")

    def write_post_flux_docs(self, relative_file: Path, docs: list[dict[str, Any]]) -> None:
        absolute_file = self.paths.flux_dir / relative_file
        if not docs:
            absolute_file.unlink(missing_ok=True)
            return
        _write_text(absolute_file, _multi_doc_yaml(docs))
        self.files.append(absolute_file)

    def write_post_flux_raw(self, relative_file: Path, content: str) -> None:
        absolute_file = self.paths.flux_dir / relative_file
        if not content.strip():
            absolute_file.unlink(missing_ok=True)
            return
        _write_text(absolute_file, content)
        self.files.append(absolute_file)


def _finalize_flux_render_state(state: _FluxRenderState) -> None:
    repos_path = state.paths.flux_dir / "helm-repositories.yaml"
    if state.repositories:
        _ensure_parent(repos_path)
        repo_yaml = "\n---\n".join(_dump_yaml(doc).strip() for doc in state.repositories) + "\n"
        repos_path.write_text(repo_yaml, encoding="utf-8")
        state.files.append(repos_path)
        state.resources.insert(0, "./helm-repositories.yaml")
    else:
        repos_path.unlink(missing_ok=True)

    kustomization_doc = {
        "apiVersion": "kustomize.config.k8s.io/v1beta1",
        "kind": "Kustomization",
        "resources": state.resources,
    }
    kustomization_path = state.paths.flux_dir / "kustomization.yaml"
    _write_text(kustomization_path, _dump_yaml(kustomization_doc))
    state.files.append(kustomization_path)


def _render_flux_app_helm_releases(
    state: _FluxRenderState, *, release_specs: list[dict[str, Any]]
) -> None:
    for release in release_specs:
        scope = release["scope"]
        release_name = release["release_name"]
        namespace = release["namespace"]
        source_name = release["source_name"]
        source_kind = release["source_kind"]
        source_url = release["source_url"]
        source_ref = release.get("source_ref", "")
        source_repo_type = release.get("source_repo_type", "default")
        if source_kind == "local_chart":
            state.ensure_namespace(namespace)
            local_chart_file_name = (
                f"post-flux-helmrender-{_file_slug(scope)}-{_file_slug(release_name)}.yaml"
            )
            state.write_post_flux_raw(
                Path(local_chart_file_name),
                _render_local_helm_chart(
                    release_name=release_name,
                    namespace=namespace,
                    chart_path=str(release["chart_ref"]),
                    values=release["values"],
                ),
            )
            continue
        is_soperator = release.get("entry_id") == SOPERATOR_APP_ID
        if is_soperator:
            snapshot = release.get("soperator_release_snapshot")
            if not isinstance(snapshot, SoperatorReleaseSnapshot):
                raise ValueError("Soperator release snapshot is required")
            write_soperator_release_snapshot(
                soperator_release_snapshot_path(
                    state.paths.reports_dir,
                    str(release.get("target_ref") or "default"),
                ),
                snapshot,
            )
            digest = str(release.get("soperator_umbrella_digest") or "").strip()
            oci_url = str(release.get("soperator_umbrella_oci_url") or "").strip()
            if not digest or not oci_url:
                raise ValueError("Soperator umbrella OCI URL and digest are required")
            state.add_repository_doc(
                repo_name=source_name,
                doc=_oci_repository_doc(
                    source_name,
                    oci_url,
                    digest=digest,
                    labels={SOPERATOR_LIFECYCLE_LABEL: SOPERATOR_LIFECYCLE_RECREATABLE},
                ),
            )
            flux_source_kind = "OCIRepository"
        elif source_kind == "helm_repository":
            state.add_repository_doc(
                repo_name=source_name,
                doc=_helm_repository_doc(source_name, source_url, repo_type=source_repo_type),
            )
            flux_source_kind = "HelmRepository"
        else:
            state.add_repository_doc(
                repo_name=source_name,
                doc=_git_repository_doc(source_name, source_url, source_ref or "main"),
            )
            flux_source_kind = "GitRepository"
        state.ensure_namespace(
            namespace,
            labels=(
                {SOPERATOR_LIFECYCLE_LABEL: SOPERATOR_LIFECYCLE_SHARED} if is_soperator else None
            ),
        )
        if is_soperator:
            state.ensure_namespace(SOPERATOR_VALUES_NAMESPACE)
            state.ensure_namespace(
                SOPERATOR_ADAPTER_NAMESPACE,
                labels={SOPERATOR_LIFECYCLE_LABEL: SOPERATOR_LIFECYCLE_SHARED},
            )
            upstream_values = release.get("soperator_upstream_values")
            adapter_docs = release.get("soperator_adapter_docs")
            post_flux_docs = release.get("soperator_post_flux_docs")
            graph_docs = release.get("soperator_graph_docs")
            if (
                not isinstance(upstream_values, dict)
                or not isinstance(adapter_docs, list)
                or not isinstance(post_flux_docs, list)
                or not isinstance(graph_docs, list)
            ):
                raise ValueError(
                    "Soperator upstream values, graph, and adapter documents are required"
                )
            state.write_doc(
                Path("configmap-terraform-fluxcd-values.yaml"),
                _configmap_doc(
                    name=SOPERATOR_VALUES_CONFIGMAP,
                    namespace=SOPERATOR_VALUES_NAMESPACE,
                    data={"values.yaml": _dump_yaml(upstream_values)},
                    labels={SOPERATOR_LIFECYCLE_LABEL: SOPERATOR_LIFECYCLE_RECREATABLE},
                ),
            )
            state.write_raw_resource(
                Path("soperator-nebius-adapter.yaml"),
                _multi_doc_yaml(adapter_docs),
            )
            state.write_raw_resource(
                Path("soperator-release-graph.yaml"),
                _multi_doc_yaml(graph_docs),
            )
            state.write_post_flux_docs(
                Path("post-flux-soperator-monitoring-dashboards.yaml"),
                post_flux_docs,
            )
        if release.get("dashboard_imports"):
            from .grafana_dashboards import content_digest, json_bytes, read_dashboard
            from .project_bundle_transaction import normalize_project_bundle_target

            for declaration in release["dashboard_imports"]:
                if not declaration.get("replay", True):
                    continue
                asset = (
                    state.paths.generated_dir
                    / "grafana_dashboards"
                    / str(release["target_ref"])
                    / "cxcli-api-imports"
                    / f"{declaration['uid']}.json"
                )
                # Private deployment caches contain the frozen generation, not
                # its original authored files. Never fall back across that boundary.
                source = normalize_project_bundle_target(
                    state.paths.project_dir,
                    asset
                    if state.frozen_dashboard_inputs
                    else state.paths.project_dir / declaration["json_file"],
                )
                dashboard = read_dashboard(source)
                if (
                    dashboard["uid"] != declaration["uid"]
                    or content_digest(dashboard, declaration.get("folder_uid", ""))
                    != declaration["sha256"]
                ):
                    raise ValueError(
                        "Declared Grafana dashboard changed; run grafana import --overwrite"
                    )
                _write_text(asset, json_bytes(dashboard).decode())
                state.files.append(asset)
        _externalize_dashboard_json_values(state, release=release)
        release_file_name = f"helmrelease-{_file_slug(scope)}-{_file_slug(release_name)}.yaml"
        state.write_doc(
            Path(release_file_name),
            _helm_release_doc(
                release_name=release_name,
                namespace=namespace,
                source_name=source_name,
                source_kind=flux_source_kind,
                chart_ref=release["chart_ref"],
                chart_version=release["chart_version"],
                interval=release["interval"],
                timeout=release["timeout"] or None,
                values=release["values"],
                depends_on=release.get("depends_on") or None,
                post_render_patches=release.get("post_render_patches") or None,
                disable_hooks=bool(release.get("disable_hooks")),
                drift_detection=release.get("drift_detection") or None,
                disable_wait=is_soperator
                or _release_has_managed_mysterybox_external_secret(release["values"]),
                labels=(
                    {SOPERATOR_LIFECYCLE_LABEL: SOPERATOR_LIFECYCLE_RECREATABLE}
                    if is_soperator
                    else None
                ),
                annotations={
                    **(
                        {"cxcli.nebius.com/app-owner": release["grafana_owner"]}
                        if release.get("grafana_owner")
                        else {}
                    ),
                    **(
                        {
                            "cxcli.nebius.com/telemetry-signals": release["telemetry_signals"],
                            "cxcli.nebius.com/telemetry-component": release["entry_id"],
                        }
                        if "telemetry_signals" in release
                        else {}
                    ),
                }
                or None,
            ),
        )


def _render_local_helm_chart(
    *,
    release_name: str,
    namespace: str,
    chart_path: str,
    values: dict[str, Any],
) -> str:
    from .compatibility_artifacts import frozen_local_chart, materialize_frozen_chart

    frozen = frozen_local_chart(chart_path)
    if frozen is not None:
        with materialize_frozen_chart(frozen) as directory:
            return _render_materialized_local_helm_chart(
                release_name=release_name,
                namespace=namespace,
                chart_path=str(directory),
                values=values,
            )
    return _render_materialized_local_helm_chart(
        release_name=release_name, namespace=namespace, chart_path=chart_path, values=values
    )


def _render_materialized_local_helm_chart(
    *, release_name: str, namespace: str, chart_path: str, values: dict[str, Any]
) -> str:
    with tempfile.TemporaryDirectory(prefix="nebius-cxcli-helm-chart-") as chart_staging_dir:
        render_chart_path = _stage_local_helm_chart(chart_path, Path(chart_staging_dir))
        _build_local_helm_chart_dependencies(render_chart_path)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml") as values_file:
            yaml.safe_dump(values, values_file, sort_keys=False)
            values_file.flush()
            command = [
                "helm",
                "template",
                release_name,
                render_chart_path,
                "--namespace",
                namespace,
                "--include-crds",
                "--values",
                values_file.name,
            ]
            result = kubernetes_process.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=180,
            )
    if result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip()
        raise ValueError(
            "local Helm chart render failed for "
            f"{chart_path}: {stderr or 'helm exited without diagnostic output'}"
        )
    rendered = result.stdout.strip()
    if not rendered:
        raise ValueError(f"local Helm chart render produced no manifests for {chart_path}")
    injected = _inject_local_chart_namespace(rendered, namespace=namespace)
    if not injected.strip():
        raise ValueError(
            f"local Helm chart render produced only hook manifests for {chart_path}; "
            "mark required hooks with nebius-cxcli.nebius.ai/include-local-render=true"
        )
    return injected


def _local_chart_metadata(chart_path: str | Path) -> dict[str, Any]:
    chart_dir = Path(chart_path)
    chart_file = chart_dir / "Chart.yaml"
    if not chart_file.exists():
        return {}
    try:
        chart = yaml.safe_load(chart_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"unable to read local Helm chart metadata for {chart_path}") from exc
    return dict(chart) if isinstance(chart, Mapping) else {}


def _local_chart_dependency_metadata(chart_dir: Path) -> list[Mapping[str, Any]]:
    lock_file = chart_dir / "Chart.lock"
    if lock_file.exists():
        try:
            lock = yaml.safe_load(lock_file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(f"unable to read local Helm chart lock for {chart_dir}") from exc
        dependencies = lock.get("dependencies") if isinstance(lock, Mapping) else None
    else:
        dependencies = _local_chart_metadata(chart_dir).get("dependencies")
    if not isinstance(dependencies, list):
        return []
    return [item for item in dependencies if isinstance(item, Mapping)]


def _local_chart_dependency_is_present(
    charts_dir: Path,
    *,
    name: str,
    version: str,
) -> bool:
    if not name or not version:
        return False
    if (charts_dir / f"{name}-{version}.tgz").is_file():
        return True
    unpacked_dir = charts_dir / name
    if not unpacked_dir.is_dir():
        return False
    metadata = _local_chart_metadata(unpacked_dir)
    return metadata.get("name") == name and str(metadata.get("version") or "") == version


def _local_chart_dependency_from_metadata_is_present(
    chart_dir: Path,
    dependency: Mapping[str, Any],
) -> bool:
    name = str(dependency.get("name") or "").strip()
    version = str(dependency.get("version") or "").strip()
    return _local_chart_dependency_is_present(chart_dir / "charts", name=name, version=version)


def _local_chart_dependencies_are_packaged(chart_dir: Path) -> bool:
    dependencies = _local_chart_dependency_metadata(chart_dir)
    if not dependencies:
        return True
    return all(
        _local_chart_dependency_from_metadata_is_present(chart_dir, dependency)
        for dependency in dependencies
    )


def _local_chart_missing_packaged_dependency_labels(chart_dir: Path) -> tuple[str, ...]:
    labels: list[str] = []
    for dependency in _local_chart_dependency_metadata(chart_dir):
        name = str(dependency.get("name") or "").strip()
        version = str(dependency.get("version") or "").strip()
        if not name or not version:
            continue
        if not _local_chart_dependency_from_metadata_is_present(chart_dir, dependency):
            labels.append(f"{name}-{version}")
    return tuple(labels)


def _remove_staged_chart_dir(staged_chart_dir: Path) -> None:
    if not staged_chart_dir.exists() and not staged_chart_dir.is_symlink():
        return
    if staged_chart_dir.is_dir() and not staged_chart_dir.is_symlink():
        shutil.rmtree(staged_chart_dir)
        return
    staged_chart_dir.unlink()


def _stage_local_helm_chart(chart_path: str, staging_root: Path) -> str:
    source_chart_dir = Path(chart_path).expanduser().resolve()
    staged_chart_dir = staging_root / source_chart_dir.name
    _remove_staged_chart_dir(staged_chart_dir)
    shutil.copytree(source_chart_dir, staged_chart_dir, symlinks=False)

    staging_root = staging_root.resolve()
    for dependency in _local_chart_metadata(source_chart_dir).get("dependencies") or ():
        if not isinstance(dependency, Mapping):
            continue
        repository = str(dependency.get("repository") or "").strip()
        if not repository.startswith("file://"):
            continue
        if _local_chart_dependency_from_metadata_is_present(source_chart_dir, dependency):
            continue
        relative_dependency_path = repository.removeprefix("file://")
        dependency_source = (source_chart_dir / relative_dependency_path).resolve()
        dependency_target = (staged_chart_dir / relative_dependency_path).resolve()
        try:
            dependency_target.relative_to(staging_root)
        except ValueError as exc:
            raise ValueError(
                f"local Helm chart dependency path escapes staging directory: {repository}"
            ) from exc
        if not dependency_source.is_dir():
            raise ValueError(f"local Helm chart dependency not found: {dependency_source}")
        if dependency_target.exists():
            continue
        dependency_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(dependency_source, dependency_target, symlinks=False)
    return str(staged_chart_dir)


def _local_chart_remote_dependency_repositories(chart_dir: Path) -> list[str]:
    repositories: list[str] = []
    seen: set[str] = set()
    for dependency in _local_chart_dependency_metadata(chart_dir):
        repository = str(dependency.get("repository") or "").strip()
        if not (repository.startswith("http://") or repository.startswith("https://")):
            continue
        if repository in seen:
            continue
        repositories.append(repository)
        seen.add(repository)
    return repositories


def _helm_repository_config_source() -> Path | None:
    configured = os.environ.get("HELM_REPOSITORY_CONFIG")
    if configured:
        return Path(configured).expanduser()

    result = kubernetes_process.run(
        ["helm", "env", "HELM_REPOSITORY_CONFIG"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return Path(value).expanduser() if value else None


def _helm_repository_config_entries_for_urls(
    source: Path,
    required_urls: set[str],
) -> list[Mapping[str, Any]]:
    try:
        config = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return []
    if not isinstance(config, Mapping):
        return []
    repositories = config.get("repositories")
    if not isinstance(repositories, list):
        return []

    entries: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for repository in repositories:
        if not isinstance(repository, Mapping):
            continue
        url = str(repository.get("url") or "").strip()
        if not url or url not in required_urls or url in seen:
            continue
        entries.append(dict(repository))
        seen.add(url)
    return entries


def _seed_helm_repository_config(target: Path, repositories: list[str]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    source = _helm_repository_config_source()
    entries: list[Mapping[str, Any]] = []
    if source and source.is_file():
        entries = _helm_repository_config_entries_for_urls(source, set(repositories))
    target.write_text(
        yaml.safe_dump({"repositories": entries}, sort_keys=False),
        encoding="utf-8",
    )


def _helm_repository_entries(config_path: Path) -> dict[str, str]:
    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(config, Mapping):
        return {}
    repositories = config.get("repositories")
    if not isinstance(repositories, list):
        return {}

    entries: dict[str, str] = {}
    for repository in repositories:
        if not isinstance(repository, Mapping):
            continue
        url = str(repository.get("url") or "").strip()
        name = str(repository.get("name") or "").strip()
        if url and name and url not in entries:
            entries[url] = name
    return entries


def _helm_output(result: subprocess.CompletedProcess[str]) -> str:
    return result.stderr.strip() or result.stdout.strip() or "helm exited without diagnostic output"


def _next_helm_repository_name(index: int, used_names: set[str]) -> str:
    while True:
        name = f"cxcli-local-{index}"
        if name not in used_names:
            used_names.add(name)
            return name
        index += 1


def _prepare_local_chart_helm_repositories(
    *,
    chart_path: str,
    repositories: list[str],
    repository_config: Path,
    repository_cache: Path,
) -> None:
    repository_cache.mkdir(parents=True, exist_ok=True)
    _seed_helm_repository_config(repository_config, repositories)
    configured = _helm_repository_entries(repository_config)
    used_names = set(configured.values())

    for index, repository in enumerate(repositories, start=1):
        repo_name = configured.get(repository)
        if repo_name:
            command = [
                "helm",
                "repo",
                "update",
                repo_name,
                "--repository-config",
                str(repository_config),
                "--repository-cache",
                str(repository_cache),
            ]
        else:
            repo_name = _next_helm_repository_name(index, used_names)
            command = [
                "helm",
                "repo",
                "add",
                repo_name,
                repository,
                "--force-update",
                "--repository-config",
                str(repository_config),
                "--repository-cache",
                str(repository_cache),
            ]
        result = kubernetes_process.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if result.returncode != 0:
            raise ValueError(
                "local Helm chart dependency repository setup failed for "
                f"{chart_path}: {_helm_output(result)}"
            )


def _run_local_helm_dependency_build(
    *,
    chart_path: str,
    chart_dir: Path,
    repository_flags: list[str] | None = None,
) -> None:
    command = [
        "helm",
        "dependency",
        "build",
        "--skip-refresh",
        *(repository_flags or ()),
        str(chart_dir),
    ]
    result = kubernetes_process.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if result.returncode != 0:
        missing = _local_chart_missing_packaged_dependency_labels(chart_dir)
        packaging_hint = (
            " Missing packaged chart dependencies: "
            + ", ".join(missing)
            + ". Package the pinned archives under charts/ to avoid live repository downloads."
            if missing
            else ""
        )
        raise ValueError(
            f"local Helm chart dependency build failed for {chart_path}: "
            f"{_helm_output(result)}{packaging_hint}"
        )


def _build_local_helm_chart_dependencies(chart_path: str) -> None:
    chart_dir = Path(chart_path)
    chart = _local_chart_metadata(chart_dir)
    if not chart.get("dependencies"):
        return
    if _local_chart_dependencies_are_packaged(chart_dir):
        return

    remote_repositories = _local_chart_remote_dependency_repositories(chart_dir)
    if remote_repositories:
        with tempfile.TemporaryDirectory(
            prefix="nebius-cxcli-helm-repositories-"
        ) as repository_temp_dir:
            repository_root = Path(repository_temp_dir)
            repository_config = repository_root / "repositories.yaml"
            repository_cache = repository_root / "repository-cache"
            _prepare_local_chart_helm_repositories(
                chart_path=chart_path,
                repositories=remote_repositories,
                repository_config=repository_config,
                repository_cache=repository_cache,
            )
            _run_local_helm_dependency_build(
                chart_path=chart_path,
                chart_dir=chart_dir,
                repository_flags=[
                    "--repository-config",
                    str(repository_config),
                    "--repository-cache",
                    str(repository_cache),
                ],
            )
        return

    _run_local_helm_dependency_build(chart_path=chart_path, chart_dir=chart_dir)


def _render_post_flux_mysterybox_eso_resources(
    state: _FluxRenderState,
    *,
    config: Any,
    target_ref: str,
    scope: str = "all",
    component_output_values: dict[str, Any] | None,
) -> None:
    objects = mysterybox_eso_extra_objects_for_target(
        config,
        target_ref=target_ref,
        scope=scope,
        component_output_values=component_output_values or {},
    )
    state.write_post_flux_docs(Path("post-flux-mysterybox-eso.yaml"), objects)


def _render_observability_trace_service(state: _FluxRenderState, config: Any, target: str) -> None:
    from .observability_intent import TRACE_SERVICE_NAME, TRACE_SERVICE_NAMESPACE, trace_receiver
    from .observability_routing import target_settings

    payload = to_plain_data(config)
    if target in soperator_target_refs(config):
        return
    routing = target_settings(payload, target)
    if not routing:
        return
    state.ensure_namespace(TRACE_SERVICE_NAMESPACE)
    from .observability_routing import effective_signals

    if "traces" not in effective_signals(payload, target):
        return
    owner = hashlib.sha256(
        json.dumps([payload.get("client_info", {}), target], sort_keys=True).encode()
    ).hexdigest()
    state.write_doc(
        Path("service-cxcli-otlp.yaml"),
        {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": TRACE_SERVICE_NAME,
                "namespace": TRACE_SERVICE_NAMESPACE,
                "annotations": {"cxcli.nebius.com/app-owner": owner},
            },
            "spec": {
                "type": "ExternalName",
                "externalName": trace_receiver(payload, target),
                "ports": [{"name": "otlp-grpc", "port": 4317, "protocol": "TCP"}],
            },
        },
    )


def render_flux(
    config: Any,
    paths: ProjectPaths,
    *,
    component_output_values: dict[str, Any] | None = None,
    ordinary_only: bool = False,
    frozen_dashboard_inputs: bool = False,
) -> list[Path]:
    legacy_dirs = [
        path
        for path in (paths.flux_dir / "apps", paths.flux_dir / "sources")
        if path.exists() and path.is_dir()
    ]
    if legacy_dirs:
        locations = ", ".join(str(path) for path in legacy_dirs)
        raise ValueError(
            "Unsupported legacy Flux layout detected. "
            "Use only flat files under generated/flux and remove: "
            f"{locations}"
        )

    release_specs = _configured_app_release_specs(
        config,
        component_output_values=component_output_values,
        ordinary_only=ordinary_only,
    )
    cluster_target_refs = enabled_cluster_target_refs(config)
    if cluster_target_refs:
        written: list[Path] = []
        release_specs_by_target: dict[str, list[dict[str, Any]]] = {
            target_ref: [] for target_ref in cluster_target_refs
        }
        for item in release_specs:
            release_specs_by_target.setdefault(str(item.get("target_ref", "")).strip(), []).append(
                item
            )
        for target_ref in cluster_target_refs:
            target_paths = replace(paths, flux_dir=flux_target_dir(paths, target_ref))
            target_specs = release_specs_by_target.get(target_ref, [])
            # Soperator owns the target root. Ordinary charts have a separate
            # resource bundle, including on the first lifecycle render.
            split_target = ordinary_only or bool(soperator_target_refs(config))
            if split_target:
                ordinary_paths = replace(target_paths, flux_dir=target_paths.flux_dir / "ordinary")
                ordinary_state = _FluxRenderState(
                    paths=ordinary_paths, frozen_dashboard_inputs=frozen_dashboard_inputs
                )
                _render_flux_app_helm_releases(
                    ordinary_state,
                    release_specs=[
                        item for item in target_specs if item.get("entry_id") != SOPERATOR_APP_ID
                    ],
                )
                _render_post_flux_mysterybox_eso_resources(
                    ordinary_state,
                    config=config,
                    target_ref=target_ref,
                    scope="ordinary",
                    component_output_values=component_output_values,
                )
                _render_observability_trace_service(ordinary_state, config, target_ref)
                _finalize_flux_render_state(ordinary_state)
                owner = hashlib.sha256(
                    json.dumps(
                        [to_plain_data(config).get("client_info", {}), target_ref], sort_keys=True
                    ).encode()
                ).hexdigest()
                for ordinary_file in ordinary_state.files:
                    # Dashboard exports are JSON data, not Kubernetes resources.
                    if (
                        not ordinary_file.is_relative_to(ordinary_paths.flux_dir)
                        or ordinary_file.name == "kustomization.yaml"
                    ):
                        continue
                    docs = list(yaml.safe_load_all(ordinary_file.read_text()))
                    for doc in docs:
                        if isinstance(doc, dict):
                            doc.setdefault("metadata", {}).setdefault("annotations", {})[
                                "cxcli.nebius.com/app-owner"
                            ] = owner
                    ordinary_file.write_text(_multi_doc_yaml(docs))
                written.extend(ordinary_state.files)
                if ordinary_only:
                    continue
                target_specs = [
                    item for item in target_specs if item.get("entry_id") == SOPERATOR_APP_ID
                ]
            state = _FluxRenderState(
                paths=target_paths, frozen_dashboard_inputs=frozen_dashboard_inputs
            )
            _render_flux_app_helm_releases(
                state,
                release_specs=target_specs,
            )
            if not ordinary_only:
                _render_post_flux_mysterybox_eso_resources(
                    state,
                    config=config,
                    target_ref=target_ref,
                    scope="protected" if split_target else "all",
                    component_output_values=component_output_values,
                )
            if not split_target:
                _render_observability_trace_service(state, config, target_ref)
            _finalize_flux_render_state(state)
            if not split_target:
                _mark_release_owner(state.files, _target_owner(config, target_ref))
            written.extend(state.files)
        return written

    state = _FluxRenderState(paths=paths, frozen_dashboard_inputs=frozen_dashboard_inputs)
    _render_flux_app_helm_releases(state, release_specs=release_specs)
    _render_post_flux_mysterybox_eso_resources(
        state,
        config=config,
        target_ref="",
        component_output_values=component_output_values,
    )
    _finalize_flux_render_state(state)
    return state.files


def _target_owner(config: Any, target_ref: str) -> str:
    return hashlib.sha256(
        json.dumps(
            [to_plain_data(config).get("client_info", {}), target_ref], sort_keys=True
        ).encode()
    ).hexdigest()


def _mark_release_owner(files: list[Path], owner: str) -> None:
    """Mark every chart release of an unsplit target bundle as owned by its target.

    Deploy does not uninstall a release that the config no longer lists; it finds
    such a release on the cluster by this mark and refuses to continue.
    """
    for file in files:
        if file.suffix != ".yaml" or file.name == "kustomization.yaml":
            continue
        docs = list(yaml.safe_load_all(file.read_text()))
        releases = [
            doc for doc in docs if isinstance(doc, dict) and doc.get("kind") == "HelmRelease"
        ]
        if not releases:
            continue
        for doc in releases:
            doc.setdefault("metadata", {}).setdefault("annotations", {})[
                "cxcli.nebius.com/app-owner"
            ] = owner
        file.write_text(_multi_doc_yaml(docs))


__all__ = ["render_flux"]
