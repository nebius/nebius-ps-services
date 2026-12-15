"""Observe a continuing Deployment worker, without enrollment or application grants."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from ai_support.deployment_control import kubernetes_ownership as kube
from ai_support.deployment_control.current_worker_inputs import WorkerInputs, read_worker_inputs
from ai_support.deployment_control.ownership_inputs import (
    ObjectPin,
    OwnershipObservationError,
    bounded_text,
)
from ai_support.login_credentials import KubernetesRuntime


@dataclass(frozen=True, slots=True, repr=False)
class KubernetesWorkerObservation:
    """Bounded facts and protected association pins, never a registered identity."""

    registration_id: str
    registration_instance_id: str
    deployment_id: str
    environment_id: str
    tenant_id: str
    application_project_id: str
    cluster_binding: str
    temporal_namespace: str
    worker_deployment_name: str
    worker_build_id: str
    release_manifest_digest: str
    configuration_digest: str
    recovery_generation: str
    namespace: kube.ObservedObject
    deployment: kube.ObservedObject
    replica_set: kube.ObservedObject
    pod: kube.ObservedObject
    deployment_generation: int
    replica_set_generation: int
    container_name: str
    service_account_name: str
    declared_image: str
    observed_image_id: str
    started_at: datetime
    completed_at: datetime
    elapsed_seconds: float
    expires_at: datetime


def _annotations(metadata: Any, expected: WorkerInputs) -> None:
    annotations = kube._mapping(kube._mapping(metadata).get("annotations"))
    for field in ("deployment_id", "environment_id", "cluster_binding"):
        if annotations.get("aep.nebius.com/" + field.replace("_", "-")) != getattr(expected, field):
            kube._fail("binding_changed")
    if (
        annotations.get("aep.nebius.com/release-manifest-digest")
        != "sha256:" + expected.release_manifest_digest
    ):
        kube._fail("binding_changed")


def _container(spec: Any, expected: WorkerInputs) -> None:
    spec = kube._mapping(spec)
    if spec.get("serviceAccountName") != expected.service_account_name:
        kube._fail("binding_changed")
    containers = spec.get("containers")
    if type(containers) is not list or not 1 <= len(containers) <= 128:
        kube._fail()
    names = [bounded_text(kube._mapping(row).get("name"), 63) for row in containers]
    if len(set(names)) != len(names) or names.count(expected.container_name) != 1:
        kube._fail("binding_changed")
    if containers[names.index(expected.container_name)].get("image") != expected.image:
        kube._fail("binding_changed")


def _owner(metadata: Any, parent: ObjectPin, kind: str) -> None:
    refs = kube._mapping(metadata).get("ownerReferences")
    if type(refs) is not list or not 1 <= len(refs) <= 32:
        kube._fail()
    controllers = [row for row in refs if kube._mapping(row).get("controller") is True]
    if len(controllers) != 1 or any(
        controllers[0].get(key) != value
        for key, value in {
            "apiVersion": "apps/v1",
            "kind": kind,
            "name": parent.name,
            "uid": parent.uid,
        }.items()
    ):
        kube._fail("binding_changed")


def _controller(
    value: Any, expected: WorkerInputs, field: str, kind: str
) -> tuple[kube.ObservedObject, int]:
    result = kube._object(value, getattr(expected, field), kind, "apps/v1", expected.namespace.name)
    _annotations(value["metadata"], expected)
    generation = value["metadata"].get("generation")
    observed = kube._mapping(value.get("status")).get("observedGeneration")
    if (
        type(generation) is not int
        or not 1 <= generation <= 9007199254740991
        or type(observed) is not int
        or observed != generation
    ):
        kube._fail("generation_unobserved")
    template = kube._mapping(kube._mapping(value.get("spec")).get("template"))
    _annotations(template.get("metadata"), expected)
    _container(template.get("spec"), expected)
    if field == "replica_set":
        _owner(value["metadata"], expected.deployment, "Deployment")
    return result, generation


def _pod(value: Any, expected: WorkerInputs) -> tuple[kube.ObservedObject, str]:
    result = kube._object(value, expected.pod, "Pod", "v1", expected.namespace.name)
    _annotations(value["metadata"], expected)
    _owner(value["metadata"], expected.replica_set, "ReplicaSet")
    _container(value.get("spec"), expected)
    status = kube._mapping(value.get("status"))
    if status.get("phase") != "Running":
        kube._fail("worker_not_running")
    rows = status.get("containerStatuses")
    if type(rows) is not list or not 1 <= len(rows) <= 128:
        kube._fail()
    names = [bounded_text(kube._mapping(row).get("name"), 63) for row in rows]
    if len(set(names)) != len(names) or names.count(expected.container_name) != 1:
        kube._fail("worker_not_running")
    selected = rows[names.index(expected.container_name)]
    state = kube._mapping(selected.get("state"))
    if set(state) != {"running"}:
        kube._fail("worker_not_running")
    kube._kube_time(kube._mapping(state["running"]).get("startedAt"))
    return result, bounded_text(selected.get("imageID"), 1024)


async def _observe(
    reader: kube._Reader, expected: WorkerInputs, started: datetime, monotonic_start: float
) -> KubernetesWorkerObservation:
    ns = expected.namespace.name

    async def bindings():
        namespace = kube._object(
            await reader.get(f"/api/v1/namespaces/{ns}"), expected.namespace, "Namespace", "v1"
        )
        deployment, deployment_generation = _controller(
            await reader.get(
                f"/apis/apps/v1/namespaces/{ns}/deployments/{expected.deployment.name}"
            ),
            expected,
            "deployment",
            "Deployment",
        )
        replica_set, replica_set_generation = _controller(
            await reader.get(
                f"/apis/apps/v1/namespaces/{ns}/replicasets/{expected.replica_set.name}"
            ),
            expected,
            "replica_set",
            "ReplicaSet",
        )
        pod, image_id = _pod(
            await reader.get(f"/api/v1/namespaces/{ns}/pods/{expected.pod.name}"), expected
        )
        return (
            namespace,
            deployment,
            replica_set,
            pod,
            deployment_generation,
            replica_set_generation,
            image_id,
        )

    first = await bindings()
    (
        namespace,
        deployment,
        replica_set,
        pod,
        deployment_generation,
        replica_set_generation,
        image_id,
    ) = await bindings()
    if first[4:] != (deployment_generation, replica_set_generation, image_id):
        kube._fail("binding_changed")
    reader.remaining()
    return KubernetesWorkerObservation(
        expected.registration_id,
        pod.uid,
        expected.deployment_id,
        expected.environment_id,
        expected.tenant_id,
        expected.application_project_id,
        expected.cluster_binding,
        expected.temporal_namespace,
        expected.worker_deployment_name,
        expected.worker_build_id,
        expected.release_manifest_digest,
        expected.configuration_digest,
        expected.recovery_generation,
        namespace,
        deployment,
        replica_set,
        pod,
        deployment_generation,
        replica_set_generation,
        expected.container_name,
        expected.service_account_name,
        expected.image,
        image_id,
        started,
        kube._now(),
        kube.monotonic() - monotonic_start,
        expected.expires_at,
    )


async def observe_kubernetes_worker_ownership(
    runtime: KubernetesRuntime, expected_file: Path | str
) -> KubernetesWorkerObservation:
    """Current bounded GETs only; runtime.namespace is this worker's namespace."""
    try:
        expected = read_worker_inputs(expected_file)
        if runtime.namespace != expected.namespace.name:
            kube._fail("invalid_worker_expectations")
        started, monotonic_start = kube._now(), kube.monotonic()
        duration = min(kube.MAX_SECONDS, (expected.expires_at - started).total_seconds())
        if duration <= 0:
            kube._fail("observation_expired")
        context = kube._tls(runtime)
        async with asyncio.timeout(duration):
            async with kube.AsyncClient(
                verify=context, timeout=kube.GET_SECONDS, follow_redirects=False, trust_env=False
            ) as client:
                reader = kube._Reader(
                    client, runtime, expected.expires_at, monotonic_start + duration
                )
                return await _observe(reader, expected, started, monotonic_start)
    except OwnershipObservationError:
        raise
    except TimeoutError:
        raise OwnershipObservationError("observation_expired") from None
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        RecursionError,
    ):
        raise OwnershipObservationError("incomplete_read") from None
