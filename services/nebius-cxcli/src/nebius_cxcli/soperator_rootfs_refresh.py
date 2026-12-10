"""Fresh jail rootfs for an in-place upgrade that crosses a release generation.

A release generation ships a jail rootfs the previous one cannot be converged to
(CUDA 12 to CUDA 13 between 4.x and 5.x, and a populate marker the new
SConfigController waits for). Such an upgrade populates the passive rootfs slot
with the target jail image and activates it with the release; folders kept on
persistent mounts are separate volumes and are not touched.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from .soperator_deployment_profile import profile_generation
from .soperator_jail_protection import verify_target_volume
from .soperator_operation import soperator_sha256
from .soperator_populate_jail import (
    PopulateJailCommandRunner,
    PopulateJailProgress,
    _job_failed,
    active_passive_populate_jail_job_manifest,
    wait_for_active_passive_populate_jail_job,
)
from .soperator_protected_data_plane import (
    bind_protected_job_authority,
    protected_job_pod_identity,
    protected_workload_identity,
)
from .soperator_status_health import nodeset_cluster_name

_NOT_REQUIRED = {"mode": "not-required"}
_NAMESPACE = "soperator"


def crosses_rootfs_generation(source_release: object, target_release: object) -> bool:
    """Whether the target release needs a jail rootfs the source cannot become."""
    if not str(source_release or "").strip():
        return False
    return profile_generation(source_release) != profile_generation(target_release)


def admitted_rootfs_refresh(admission: object) -> Mapping[str, Any] | None:
    """Return the slot transition an in-place admission recorded, if it has one."""
    if not isinstance(admission, Mapping) or admission.get("strategy") != "in-place":
        return None
    transition = admission.get("rootfsTransition")
    if not isinstance(transition, Mapping) or transition == _NOT_REQUIRED:
        return None
    return transition


def _kubectl(context: str, *args: str) -> list[str]:
    return ["kubectl", "--context", context, "-n", _NAMESPACE, *args]


_POPULATE = "rootfs-in-place-populate"
_BINDING = "rootfs-in-place-populate-binding"


def _read(runner: Any, context: str, kind: str, name: str = "") -> Mapping[str, Any]:
    args = _kubectl(context, "get", kind, *([name] if name else []), "-o", "json")
    result = runner(args)
    try:
        value = json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise RuntimeError("rootfs refresh observation is invalid") from exc
    if result.returncode != 0 or not isinstance(value, Mapping):
        raise RuntimeError("rootfs refresh observation is unavailable")
    return value


def _checkpoint(
    journal: Any, name: str, intent: Mapping, evidence: Mapping, *, verify_only: bool
) -> None:
    previous = journal.stage(name)
    if previous is not None and previous.get("intent") != intent:
        raise RuntimeError("rootfs refresh recorded intent changed")
    if previous is not None and previous.get("status") == "complete":
        if previous.get("evidence") != evidence:
            raise RuntimeError("rootfs refresh recorded identity changed")
        return
    if verify_only:
        raise RuntimeError("rootfs refresh completion evidence is missing")
    journal.begin_stage(name=name, intent=intent)
    journal.complete_stage(name=name, evidence=evidence)


def bind_refresh_target(
    runner: Any, *, context: str, preflight: Any, journal: Any, verify_only: bool
) -> dict[str, str]:
    """Bind physical identity only after the storage barrier established the slot."""
    source = _read(runner, context, "pvc", preflight.live_pvc_name)
    if (
        source.get("metadata", {}).get("name") != preflight.live_pvc_name
        or source.get("metadata", {}).get("namespace") != _NAMESPACE
        or source.get("metadata", {}).get("uid") != preflight.live_pvc_uid
    ):
        raise RuntimeError("rootfs refresh source PVC identity changed")
    pvc = _read(runner, context, "pvc", preflight.target_pvc_name)
    pv = _read(runner, context, "pv", preflight.storage_authority["targetGeneration"]["pv_name"])
    pv_uid = verify_target_volume(preflight.storage_authority, pvc=pvc, pv=pv)
    if (
        pvc["metadata"].get("namespace") != _NAMESPACE
        or pvc.get("status", {}).get("phase") != "Bound"
        or pvc.get("spec", {}).get("storageClassName") != preflight.target_storage_class_name
        or pvc.get("spec", {}).get("resources", {}).get("requests", {}).get("storage")
        != preflight.target_capacity
    ):
        raise RuntimeError("rootfs refresh target PVC differs from admission")
    storage_class = _read(runner, context, "storageclass", preflight.target_storage_class_name)
    if storage_class.get("provisioner") != preflight.target_provisioner:
        raise RuntimeError("rootfs refresh storage provisioner changed")
    identities = {"pvcUid": pvc["metadata"]["uid"], "pvUid": pv_uid}
    _checkpoint(
        journal,
        "rootfs-passive-target-identity",
        {"pvcName": preflight.target_pvc_name, "targetSlot": preflight.target_slot},
        identities,
        verify_only=verify_only,
    )
    return identities


def _target_consumers(
    pods: Mapping[str, Any], *, claim: str, job: Mapping[str, Any] | None
) -> list[Mapping]:
    items = pods.get("items")
    if not isinstance(items, list) or any(not isinstance(pod, Mapping) for pod in items):
        raise RuntimeError("rootfs refresh consumer inventory is incomplete")
    consumers = []
    for pod in items:
        if not any(
            volume.get("persistentVolumeClaim", {}).get("claimName") == claim
            for volume in pod.get("spec", {}).get("volumes", [])
        ):
            continue
        # A label or terminal phase never exempts a writer. Only the exact
        # controller-owned, admitted population Pod may consume this slot.
        owners = pod.get("metadata", {}).get("ownerReferences", [])
        if job and any(
            owner.get("kind") == "Job"
            and owner.get("controller") is True
            and owner.get("uid") == job["metadata"]["uid"]
            for owner in owners
        ):
            protected_job_pod_identity(job=job, pod=pod)
            continue
        consumers.append(pod)
    return consumers


def refresh_passive_rootfs(
    runner: PopulateJailCommandRunner,
    *,
    transition: Mapping[str, Any],
    adapter_state: Mapping[str, Any],
    target_image: str,
    kube_context: str,
    journal: Any,
    preflight: Any,
    operation_id: str,
    fencing_epoch: int,
    read_live_claim: Callable[[], str],
    assert_authority: Callable[[], object],
    ensure_job: Callable[..., tuple[str, str]],
    verify_job_pod: Callable[..., str],
    verify_activation: Callable[[list[Mapping]], None],
    verify_only: bool = False,
    on_progress: Callable[[PopulateJailProgress], None] | None = None,
) -> dict[str, Any]:
    """Create at most one population Job and reconcile only its recorded identity."""
    slot, claim = preflight.target_slot, preflight.target_pvc_name
    if (
        transition.get("desiredActiveSlot") != slot
        or transition.get("targetPvcName") != claim
        or transition.get("livePvcName") != preflight.live_pvc_name
        or claim == preflight.live_pvc_name
    ):
        raise RuntimeError("rootfs refresh differs from its sealed admission")
    if adapter_state.get("activeSlot") != slot or adapter_state.get("activePvc") != claim:
        raise RuntimeError("rootfs refresh target slot differs from the rendered storage adapter")
    if target_image != preflight.target_image or "@sha256:" not in target_image:
        raise RuntimeError("rootfs refresh target image differs from admission")
    assert_authority()
    _checkpoint(
        journal,
        "rootfs-admission-decision",
        preflight.as_payload(),
        preflight.as_payload(),
        verify_only=verify_only,
    )
    identities = bind_refresh_target(
        runner, context=kube_context, preflight=preflight, journal=journal, verify_only=verify_only
    )
    previous = journal.stage(_POPULATE)
    completed = previous is not None and previous.get("status") == "complete"
    if verify_only and not completed:
        raise RuntimeError("rootfs refresh population completion is missing")
    epoch = previous["intent"]["fenceEpoch"] if previous else fencing_epoch
    manifest = bind_protected_job_authority(
        active_passive_populate_jail_job_manifest(
            namespace=_NAMESPACE,
            target_ref=f"cxcli-{operation_id.removeprefix('sha256:')[:12]}-rootfs",
            image=target_image,
            passive_slot=slot,
            passive_pvc=claim,
            operation_purpose="populate-passive-target",
        ),
        operation_id=operation_id,
        fence_epoch=epoch,
        pvc_uid=identities["pvcUid"],
    )
    job_spec, job_metadata = manifest.get("spec"), manifest.get("metadata")
    if not isinstance(job_spec, dict) or not isinstance(job_metadata, Mapping):
        raise RuntimeError("rootfs refresh Job manifest is invalid")
    job_spec.pop("ttlSecondsAfterFinished", None)
    job_name = job_metadata["name"]
    intent = {
        "admissionReceiptSha256": preflight.receipt_sha256,
        **identities,
        "fenceEpoch": epoch,
        "workloadSha256": protected_workload_identity(manifest).workload_sha256,
    }
    if previous is not None and previous.get("intent") != intent:
        raise RuntimeError("rootfs refresh population intent changed")
    # Inspect consumers before persisting intent or creating a writer. Before
    # completion even a legitimate target activation is an unsafe intervention.
    pods = _read(runner, kube_context, "pods")
    existing_job = None
    if previous is not None:
        existing_job = _read(runner, kube_context, "job", job_name)
        if _job_failed(existing_job) or existing_job.get("status", {}).get("failed", 0):
            raise RuntimeError("rootfs refresh population failed; recorded Job cannot be recreated")
    consumers = _target_consumers(pods, claim=claim, job=existing_job)
    live_claim = read_live_claim()
    if live_claim not in {preflight.live_pvc_name, claim}:
        raise RuntimeError("rootfs refresh live claim changed outside the admitted transition")
    active = bool(consumers) or live_claim == claim
    if active and not completed:
        raise RuntimeError(
            "rootfs refresh target is consumed without completed population evidence"
        )
    if active:
        verify_activation(consumers)
    if previous is None:
        journal.begin_stage(name=_POPULATE, intent=intent)
    binding = journal.stage(_BINDING)
    bound = binding.get("evidence", {}) if binding else {}
    assert_authority()
    uid, workload = ensure_job(
        manifest,
        allow_create=previous is None and not verify_only,
        expected_job_uid=bound.get("jobUid"),
        expected_workload_sha256=bound.get("workloadSha256"),
    )
    _checkpoint(
        journal,
        _BINDING,
        intent,
        {"jobUid": uid, "workloadSha256": workload},
        verify_only=verify_only,
    )
    wait_for_active_passive_populate_jail_job(
        runner,
        namespace=_NAMESPACE,
        job_name=job_name,
        expected_image=target_image,
        expected_job_uid=uid,
        kube_context=kube_context,
        on_progress=on_progress,
        stall_timeout_seconds=1500,
    )
    pod_digest = verify_job_pod(name=job_name, uid=uid, expected_workload_sha256=workload)
    assert_authority()
    # Recheck both physical identity and consumers after the Job finishes.
    bind_refresh_target(
        runner, context=kube_context, preflight=preflight, journal=journal, verify_only=True
    )
    job = _read(runner, kube_context, "job", job_name)
    consumers = _target_consumers(_read(runner, kube_context, "pods"), claim=claim, job=job)
    if consumers or read_live_claim() == claim:
        if not completed:
            raise RuntimeError("rootfs refresh target activation preceded population completion")
        verify_activation(consumers)
    evidence = {
        "schema": "nebius-cxcli.in-place-rootfs-population.v1",
        "operationId": operation_id,
        "admissionReceiptSha256": preflight.receipt_sha256,
        "slot": slot,
        "pvcName": claim,
        "image": target_image,
        "job": job_name,
        "jobUid": uid,
        "workloadSha256": workload,
        "podIdentitySha256": pod_digest,
        **identities,
    }
    evidence["receiptSha256"] = soperator_sha256(evidence)
    _checkpoint(journal, _POPULATE, intent, evidence, verify_only=verify_only)
    if not verify_only and journal.snapshot().get("status") != "complete":
        journal.seal()
    return evidence


def sealed_refresh_evidence(
    payload: Mapping,
    *,
    preflight: Any,
    operation_id: str,
    cluster_id: str,
    kubernetes_uid: str,
    source_release: str,
    target_release: str,
    infrastructure_sha256: str,
) -> dict:
    """Validate the stable population receipt used by completed storage and campaign handoff."""
    expected = {
        "operationId": operation_id,
        "clusterId": cluster_id,
        "kubernetesUid": kubernetes_uid,
        "sourceRelease": source_release,
        "targetRelease": target_release,
        "targetJailImage": preflight.target_image,
        "rootfsClassificationSha256": preflight.receipt_sha256,
        "infrastructureReceiptSha256": infrastructure_sha256,
    }
    if (
        payload.get("schema") != "nebius-cxcli.soperator-recovery-journal.v4"
        or payload.get("status") != "complete"
        or any(payload.get(k) != v for k, v in expected.items())
    ):
        raise RuntimeError("Completed rootfs refresh journal identity is invalid")
    stages = payload.get("stages", {})
    required = {"rootfs-admission-decision", "rootfs-passive-target-identity", _BINDING, _POPULATE}
    if set(stages) != required or any(
        stages[name].get("status") != "complete" for name in required
    ):
        raise RuntimeError("Completed rootfs refresh journal is incomplete")
    evidence = dict(stages[_POPULATE]["evidence"])
    digest = evidence.pop("receiptSha256", None)
    if digest != soperator_sha256(evidence):
        raise RuntimeError("Completed rootfs refresh receipt digest changed")
    if (
        evidence.get("operationId") != operation_id
        or evidence.get("admissionReceiptSha256") != preflight.receipt_sha256
        or evidence.get("image") != preflight.target_image
        or evidence.get("pvcName") != preflight.target_pvc_name
        or evidence.get("slot") != preflight.target_slot
        or stages["rootfs-admission-decision"]["evidence"] != preflight.as_payload()
        or stages["rootfs-passive-target-identity"]["evidence"]
        != {k: evidence.get(k) for k in ("pvUid", "pvcUid")}
        or stages[_BINDING]["evidence"]
        != {k: evidence.get(k) for k in ("jobUid", "workloadSha256")}
        or any(
            not evidence.get(k)
            for k in ("pvUid", "pvcUid", "jobUid", "workloadSha256", "podIdentitySha256")
        )
    ):
        raise RuntimeError("Completed rootfs refresh evidence differs from admission or identity")
    return {**evidence, "receiptSha256": digest}


def verify_activated_consumers(
    runner: Any, *, context: str, consumers: list[Mapping], cluster_name: str, claim: str
) -> None:
    """Follow controller UIDs to the admitted SlurmCluster; labels cannot authorize a mount."""
    cluster = _read(runner, context, "slurmclusters.slurm.nebius.ai", cluster_name)
    metadata = cluster.get("metadata", {})
    sources = cluster.get("spec", {}).get("volumeSources", [])
    if (
        metadata.get("name") != cluster_name
        or metadata.get("namespace") != _NAMESPACE
        or not metadata.get("uid")
        or [
            row.get("persistentVolumeClaim", {}).get("claimName")
            for row in sources
            if row.get("name") == "jail"
        ]
        != [claim]
    ):
        raise RuntimeError("Rootfs activation SlurmCluster identity or claim changed")
    kinds = {
        ("apps", "StatefulSet"): "statefulsets.apps",
        ("apps.kruise.io", "StatefulSet"): "statefulsets.apps.kruise.io",
        ("apps", "ReplicaSet"): "replicasets.apps",
        ("apps", "Deployment"): "deployments.apps",
        ("batch", "Job"): "jobs.batch",
        ("batch", "CronJob"): "cronjobs.batch",
        ("slurm.nebius.ai", "NodeSet"): "nodesets.slurm.nebius.ai",
        ("slurm.nebius.ai", "SlurmCluster"): "slurmclusters.slurm.nebius.ai",
    }
    for pod in consumers:
        current = pod
        seen = set()
        for _ in range(6):
            owners = [
                owner
                for owner in current.get("metadata", {}).get("ownerReferences", [])
                if isinstance(owner, Mapping) and owner.get("controller") is True
            ]
            if (
                len(owners) != 1
                or not owners[0].get("uid")
                or not owners[0].get("name")
                or owners[0]["uid"] in seen
            ):
                raise RuntimeError("Target rootfs has an unauthenticated consumer")
            owner = owners[0]
            identity = (str(owner.get("apiVersion", "")).partition("/")[0], owner.get("kind"))
            if identity not in kinds:
                raise RuntimeError("Target rootfs has an unauthenticated consumer API")
            seen.add(owner["uid"])
            if owner["kind"] == "SlurmCluster":
                if owner["name"] != cluster_name or owner["uid"] != metadata["uid"]:
                    raise RuntimeError("Target rootfs consumer belongs to another SlurmCluster")
                break
            current = _read(runner, context, kinds[identity], owner["name"])
            observed = current.get("metadata", {})
            if (
                observed.get("uid") != owner["uid"]
                or observed.get("name") != owner["name"]
                or observed.get("namespace") != _NAMESPACE
                or current.get("kind") != owner["kind"]
                or str(current.get("apiVersion", "")).partition("/")[0] != identity[0]
            ):
                raise RuntimeError("Target rootfs consumer controller identity changed")
            if owner["kind"] == "NodeSet":
                jail = current.get("spec", {}).get("slurmd", {}).get("volumes", {}).get("jail", {})
                if (
                    nodeset_cluster_name(current) != cluster_name
                    or jail.get("persistentVolumeClaim", {}).get("claimName") != claim
                ):
                    raise RuntimeError("Target rootfs consumer NodeSet binding changed")
                break
        else:
            raise RuntimeError("Target rootfs consumer controller chain is too deep")
