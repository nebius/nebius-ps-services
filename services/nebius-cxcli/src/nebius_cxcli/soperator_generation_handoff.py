"""Cluster preparation that Soperator 5 needs before its release graph is applied.

Soperator 5 pins control-plane and worker-side pods by the node label
``slurm.nebius.ai/nodeset`` and no longer installs the security profiles
operator. A cluster created for an earlier release has neither the label on
its nodes nor a reason to keep the adapter's AppArmor profile.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import kubernetes_process
from .soperator_enroot import ENROOT_PROFILE_NAME

ROLE_LABEL = "slurm.nebius.ai/nodeset"
WORKLOAD_LABEL = "slurm.nebius.ai/workload"
_PROFILE_RESOURCE = "apparmorprofiles.security-profiles-operator.x-k8s.io"
_PROFILE_CRD = "apparmorprofiles.security-profiles-operator.x-k8s.io"


def targets_generation_5(umbrella_values: Mapping[str, Any]) -> bool:
    """Return whether rendered umbrella values follow the Soperator 5 contract."""
    nodesets = umbrella_values.get("nodesets")
    return (
        isinstance(nodesets, Mapping)
        and bool(nodesets.get("clusterName"))
        and "securityProfilesOperator" not in umbrella_values
    )


def _kubectl(
    args: list[str], *, env: Mapping[str, str], cache_dir: Path, timeout: int = 120
) -> str:
    result = kubernetes_process.run(
        ["kubectl", "--cache-dir", str(cache_dir), *args],
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    return str(result.stdout or "")


def missing_role_labels(nodes: Mapping[str, Any]) -> dict[str, str]:
    """Return node name -> role for nodes that have a workload role but no role label."""
    missing: dict[str, str] = {}
    for node in nodes.get("items", []):
        metadata = node.get("metadata", {}) if isinstance(node, Mapping) else {}
        labels = metadata.get("labels") or {}
        name, role = str(metadata.get("name") or ""), str(labels.get(WORKLOAD_LABEL) or "")
        if name and role and ROLE_LABEL not in labels:
            missing[name] = role
    return missing


def label_node_roles(*, env: Mapping[str, str], cache_dir: Path) -> tuple[str, ...]:
    """Give existing nodes the role label, without changing node-group templates.

    A template change makes Managed Kubernetes replace every node of the group,
    so nodes that already run are labelled in place. New node groups carry the
    label in their template from creation.
    """
    nodes = json.loads(_kubectl(["get", "nodes", "-o", "json"], env=env, cache_dir=cache_dir))
    labelled = []
    for name, role in sorted(missing_role_labels(nodes).items()):
        # No --overwrite: an existing different value is someone else's decision.
        _kubectl(["label", "node", name, f"{ROLE_LABEL}={role}"], env=env, cache_dir=cache_dir)
        labelled.append(name)
    return tuple(labelled)


def retire_enroot_profile(*, env: Mapping[str, str], cache_dir: Path) -> bool:
    """Delete the adapter's AppArmor profile while its operator can still finalize it."""
    crd = _kubectl(
        ["get", "crd", _PROFILE_CRD, "--ignore-not-found", "-o", "name"],
        env=env,
        cache_dir=cache_dir,
    ).strip()
    if not crd:
        return False
    present = _kubectl(
        [
            "get",
            _PROFILE_RESOURCE,
            ENROOT_PROFILE_NAME,
            "-n",
            "soperator",
            "--ignore-not-found",
            "-o",
            "name",
        ],
        env=env,
        cache_dir=cache_dir,
    ).strip()
    if not present:
        return False
    try:
        _delete_profile(env=env, cache_dir=cache_dir)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(
            f"The AppArmor profile resource {ENROOT_PROFILE_NAME} could not be deleted. Its "
            "finalizer needs the security profiles operator; if that operator is already "
            "gone, remove the finalizer from the resource and rerun the same command"
        ) from exc
    return True


def _delete_profile(*, env: Mapping[str, str], cache_dir: Path) -> None:
    _kubectl(
        [
            "delete",
            _PROFILE_RESOURCE,
            ENROOT_PROFILE_NAME,
            "-n",
            "soperator",
            "--ignore-not-found",
            "--wait=true",
            "--timeout=180s",
        ],
        env=env,
        cache_dir=cache_dir,
        timeout=240,
    )


def prepare_cluster(
    umbrella_values: Mapping[str, Any], *, env: Mapping[str, str], cache_dir: Path
) -> dict[str, Any]:
    """Run the idempotent Soperator 5 preparation; a no-op for earlier releases."""
    if not targets_generation_5(umbrella_values):
        return {}
    return {
        "enrootProfileRetired": retire_enroot_profile(env=env, cache_dir=cache_dir),
        "nodesLabelled": list(label_node_roles(env=env, cache_dir=cache_dir)),
    }
