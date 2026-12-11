"""Authenticated bounded Kubernetes GET observations; no SQL or execution grant.

An installer Lease and a lifecycle Job are separate identities. This observer
requires advancing renewal by the pinned installer, and a running pinned Job
Pod. It neither elects an owner nor proves old-writer quiescence or release trust.
"""

from __future__ import annotations

import asyncio
import re
import ssl
from asyncio import sleep
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any, Never

import httpx
from httpx import AsyncClient

from ai_support.contracts import strict_json
from ai_support.deployment_control.inputs import protected_read
from ai_support.deployment_control.ownership_inputs import (
    ObjectPin,
    OwnershipInputs,
    OwnershipObservationError,
    bounded_text,
    read_ownership_inputs,
)
from ai_support.login_credentials import KubernetesRuntime

MAX_SECONDS = 60.0
GET_SECONDS = 5.0
RESPONSE_BYTES = 1024 * 1024
AGGREGATE_BYTES = 8 * RESPONSE_BYTES
MAX_GETS = 128
POLL_SECONDS = 0.5
_CA = re.compile(
    rb"\s*(?:-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*)+\Z"
)


@dataclass(frozen=True, slots=True)
class ObservedObject:
    name: str
    uid: str
    resource_version: str


@dataclass(frozen=True, slots=True, repr=False)
class KubernetesOwnershipObservation:
    deployment_id: str
    environment_id: str
    owner_id: str
    cluster_binding: str
    operation_id: str
    deployment_lock_id: str
    release_manifest_digest: str
    registration_instance_id: str
    coordination_namespace: ObservedObject
    workload_namespace: ObservedObject
    lease: ObservedObject
    job: ObservedObject
    pod: ObservedObject
    holder_identity: str
    lease_duration_seconds: int
    lease_transitions: int
    initial_renew_time: datetime
    latest_renew_time: datetime
    container_name: str
    service_account_name: str
    declared_image: str
    observed_image_id: str
    started_at: datetime
    completed_at: datetime
    elapsed_seconds: float
    lease_remaining_seconds: float
    expires_at: datetime


def _now() -> datetime:
    return datetime.now(UTC)


def _fail(code: str = "invalid_observation") -> Never:
    raise OwnershipObservationError(code)


def _mapping(value: Any) -> dict[str, Any]:
    if type(value) is not dict:
        _fail()
    return value


def _kube_time(value: Any) -> datetime:
    if (
        type(value) is not str
        or re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z", value) is None
    ):
        _fail()
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _annotations(metadata: dict[str, Any], expected: OwnershipInputs, *, operation: bool) -> None:
    fields: tuple[str, ...] = (
        "deployment_id",
        "environment_id",
        "owner_id",
        "cluster_binding",
        "deployment_lock_id",
    )
    if operation:
        fields += ("operation_id", "release_manifest_digest")
    annotations = _mapping(metadata.get("annotations"))
    for field in fields:
        if annotations.get("aep.nebius.com/" + field.replace("_", "-")) != getattr(expected, field):
            _fail("binding_changed")


def _object(
    value: Any, pin: ObjectPin, kind: str, api: str, namespace: str | None = None
) -> ObservedObject:
    obj = _mapping(value)
    metadata = _mapping(obj.get("metadata"))
    if (
        obj.get("kind") != kind
        or obj.get("apiVersion") != api
        or metadata.get("name") != pin.name
        or metadata.get("uid") != pin.uid
        or metadata.get("deletionTimestamp") is not None
        or (namespace is not None and metadata.get("namespace") != namespace)
    ):
        _fail("binding_changed")
    return ObservedObject(pin.name, pin.uid, bounded_text(metadata.get("resourceVersion")))


def _container(spec: Any, expected: OwnershipInputs) -> None:
    spec = _mapping(spec)
    if spec.get("serviceAccountName") != expected.service_account_name:
        _fail("binding_changed")
    containers = spec.get("containers")
    if type(containers) is not list or not 1 <= len(containers) <= 128:
        _fail()
    names = [bounded_text(_mapping(row).get("name"), 63) for row in containers]
    if len(set(names)) != len(names) or names.count(expected.container_name) != 1:
        _fail("binding_changed")
    selected = containers[names.index(expected.container_name)]
    if selected.get("image") != expected.image:
        _fail("binding_changed")


def _job(value: Any, expected: OwnershipInputs) -> ObservedObject:
    result = _object(value, expected.job, "Job", "batch/v1", expected.workload_namespace.name)
    _annotations(value["metadata"], expected, operation=True)
    spec = _mapping(value.get("spec"))
    if spec.get("suspend", False) is not False:
        _fail("job_not_running")
    template = _mapping(spec.get("template"))
    _annotations(_mapping(template.get("metadata")), expected, operation=True)
    _container(template.get("spec"), expected)
    conditions = _mapping(value.get("status")).get("conditions", [])
    if type(conditions) is not list or len(conditions) > 32:
        _fail()
    for condition in conditions:
        row = _mapping(condition)
        if (
            row.get("type") in {"Complete", "Failed", "FailureTarget", "SuccessCriteriaMet"}
            and row.get("status") != "False"
        ):
            _fail("job_not_running")
    return result


def _pod(value: Any, expected: OwnershipInputs) -> tuple[ObservedObject, str]:
    result = _object(value, expected.pod, "Pod", "v1", expected.workload_namespace.name)
    _annotations(value["metadata"], expected, operation=True)
    refs = value["metadata"].get("ownerReferences")
    if type(refs) is not list or not 1 <= len(refs) <= 32:
        _fail()
    controllers = [row for row in refs if _mapping(row).get("controller") is True]
    if len(controllers) != 1 or any(
        controllers[0].get(key) != item
        for key, item in {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "name": expected.job.name,
            "uid": expected.job.uid,
        }.items()
    ):
        _fail("binding_changed")
    _container(value.get("spec"), expected)
    status = _mapping(value.get("status"))
    if status.get("phase") != "Running":
        _fail("pod_not_running")
    rows = status.get("containerStatuses")
    if type(rows) is not list or not 1 <= len(rows) <= 128:
        _fail()
    names = [bounded_text(_mapping(row).get("name"), 63) for row in rows]
    if len(set(names)) != len(names) or names.count(expected.container_name) != 1:
        _fail("pod_not_running")
    selected = rows[names.index(expected.container_name)]
    state = _mapping(selected.get("state"))
    if set(state) != {"running"}:
        _fail("pod_not_running")
    _kube_time(_mapping(state["running"]).get("startedAt"))
    return result, bounded_text(selected.get("imageID"), 1024)


@dataclass(frozen=True, slots=True)
class _Lease:
    object: ObservedObject
    duration: int
    transitions: int
    acquire: datetime
    renew: datetime


def _lease(value: Any, expected: OwnershipInputs) -> _Lease:
    obj = _object(
        value,
        expected.lease,
        "Lease",
        "coordination.k8s.io/v1",
        expected.coordination_namespace.name,
    )
    _annotations(value["metadata"], expected, operation=False)
    spec = _mapping(value.get("spec"))
    duration, transitions = spec.get("leaseDurationSeconds"), spec.get("leaseTransitions")
    if spec.get("holderIdentity") != expected.holder_identity:
        _fail("binding_changed")
    if (
        type(duration) is not int
        or not 1 <= duration <= 86400
        or type(transitions) is not int
        or not 0 <= transitions <= 2147483647
        or spec.get("strategy") is not None
        or spec.get("preferredHolder") is not None
    ):
        _fail()
    acquire, renew = _kube_time(spec.get("acquireTime")), _kube_time(spec.get("renewTime"))
    if acquire > renew:
        _fail()
    return _Lease(obj, duration, transitions, acquire, renew)


def _tls(runtime: KubernetesRuntime) -> ssl.SSLContext:
    return _tls_bytes(protected_read(runtime.ca_file, 65536))


def _tls_bytes(raw: bytes) -> ssl.SSLContext:
    if not _CA.fullmatch(raw):
        _fail("invalid_tls_input")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cadata=raw.decode("ascii"))
    if context.cert_store_stats()["x509_ca"] < 1 or context.keylog_filename is not None:
        _fail("invalid_tls_input")
    return context


def _token(runtime: KubernetesRuntime) -> str:
    # Reopen for each GET. Credentials never enter the observation; Python/HTTPX
    # reference release is not secret-memory zeroization.
    raw = protected_read(runtime.token_file, 16384)
    return bounded_text(raw.decode("ascii").strip(), 16384)


class _Reader:
    def __init__(
        self,
        client: AsyncClient,
        runtime: KubernetesRuntime,
        expires_at: datetime,
        deadline: float,
    ):
        self.client, self.runtime, self.expires_at, self.deadline = (
            client,
            runtime,
            expires_at,
            deadline,
        )
        self.count, self.bytes_read = 0, 0

    def remaining(self) -> float:
        remaining = min(self.deadline - monotonic(), (self.expires_at - _now()).total_seconds())
        if remaining <= 0:
            _fail("observation_expired")
        return remaining

    async def get(self, path: str) -> Any:
        _, value = await self._exchange("GET", path, None, frozenset({200}))
        return value

    async def _exchange(
        self, method: str, path: str, body: bytes | None, statuses: frozenset[int]
    ) -> tuple[int, Any]:
        # Internal transport only; operation owners supply closed paths and methods.
        timeout = min(GET_SECONDS, self.remaining())
        self.count += 1
        if self.count > MAX_GETS:
            _fail("observation_limit")
        token = _token(self.runtime)
        headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        async with asyncio.timeout(timeout):
            async with self.client.stream(
                method,
                self.runtime.api_origin + path,
                headers=headers,
                content=body,
                timeout=timeout,
            ) as response:
                del token
                if (
                    response.status_code not in statuses
                    or response.headers.get("Content-Encoding", "identity") != "identity"
                    or response.headers.get("Content-Type", "").split(";", 1)[0].strip()
                    != "application/json"
                ):
                    _fail("incomplete_read")
                length = response.headers.get("Content-Length")
                if length is not None and (
                    re.fullmatch(r"[0-9]{1,8}", length) is None or int(length) > RESPONSE_BYTES
                ):
                    _fail("observation_limit")
                raw = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    self.bytes_read += len(chunk)
                    if len(raw) + len(chunk) > RESPONSE_BYTES or self.bytes_read > AGGREGATE_BYTES:
                        _fail("observation_limit")
                    raw.extend(chunk)
                    self.remaining()
                if length is not None and len(raw) != int(length):
                    _fail("incomplete_read")
        self.remaining()
        return response.status_code, strict_json(bytes(raw), max_bytes=RESPONSE_BYTES)


async def _observe(
    reader: _Reader, expected: OwnershipInputs, started: datetime, monotonic_start: float
) -> KubernetesOwnershipObservation:
    ns = expected.workload_namespace.name
    lease_path = f"/apis/coordination.k8s.io/v1/namespaces/{expected.coordination_namespace.name}/leases/{expected.lease.name}"

    async def bindings():
        coordination = _object(
            await reader.get(f"/api/v1/namespaces/{expected.coordination_namespace.name}"),
            expected.coordination_namespace,
            "Namespace",
            "v1",
        )
        workload = (
            coordination
            if expected.workload_namespace == expected.coordination_namespace
            else _object(
                await reader.get(f"/api/v1/namespaces/{ns}"),
                expected.workload_namespace,
                "Namespace",
                "v1",
            )
        )
        job = _job(
            await reader.get(f"/apis/batch/v1/namespaces/{ns}/jobs/{expected.job.name}"), expected
        )
        pod, image_id = _pod(
            await reader.get(f"/api/v1/namespaces/{ns}/pods/{expected.pod.name}"), expected
        )
        return coordination, workload, job, pod, image_id

    await bindings()
    observed_renewal = monotonic()
    first = latest = _lease(await reader.get(lease_path), expected)

    async def next_lease() -> _Lease:
        nonlocal latest, observed_renewal
        request_started = monotonic()
        if request_started >= observed_renewal + latest.duration:
            _fail("lease_expired")
        current = _lease(await reader.get(lease_path), expected)
        now = monotonic()
        # An HTTP wait cannot revive a lease that expired while it was in flight.
        if now >= observed_renewal + latest.duration:
            _fail("lease_expired")
        if (
            current.duration != first.duration
            or current.transitions != first.transitions
            or current.acquire != first.acquire
            or current.renew < latest.renew
            or (
                current.renew > latest.renew
                and current.object.resource_version == latest.object.resource_version
            )
        ):
            _fail("binding_changed")
        if current.renew > latest.renew:
            observed_renewal = request_started
        latest = current
        return current

    while latest.renew == first.renew:
        await sleep(min(POLL_SECONDS, reader.remaining()))
        await next_lease()
    coordination, workload, job, pod, image_id = await bindings()
    latest = await next_lease()
    remaining = reader.remaining()
    finished = monotonic()
    lease_remaining = min(remaining, observed_renewal + latest.duration - finished)
    if lease_remaining <= 0:
        _fail("lease_expired")
    return KubernetesOwnershipObservation(
        expected.deployment_id,
        expected.environment_id,
        expected.owner_id,
        expected.cluster_binding,
        expected.operation_id,
        expected.deployment_lock_id,
        expected.release_manifest_digest,
        expected.registration_instance_id,
        coordination,
        workload,
        latest.object,
        job,
        pod,
        expected.holder_identity,
        latest.duration,
        latest.transitions,
        first.renew,
        latest.renew,
        expected.container_name,
        expected.service_account_name,
        expected.image,
        image_id,
        started,
        _now(),
        finished - monotonic_start,
        lease_remaining,
        expected.expires_at,
    )


async def observe_kubernetes_ownership(
    runtime: KubernetesRuntime, expected_file: Path | str
) -> KubernetesOwnershipObservation:
    """Read protected pins and observe them; no registry, database, or write authority.

    KubernetesRuntime.namespace is the coordination namespace. All paths are
    constructed from the two closed namespace/object pins. Resource versions are
    opaque: current GETs omit resourceVersion rather than requesting stale data.
    """
    try:
        expected = read_ownership_inputs(expected_file)
        if runtime.namespace != expected.coordination_namespace.name:
            _fail("invalid_expectations")
        started, monotonic_start = _now(), monotonic()
        duration = min(MAX_SECONDS, (expected.expires_at - started).total_seconds())
        if duration <= 0:
            _fail("observation_expired")
        context = _tls(runtime)
        async with asyncio.timeout(duration):
            async with AsyncClient(
                verify=context, timeout=GET_SECONDS, follow_redirects=False, trust_env=False
            ) as client:
                reader = _Reader(client, runtime, expected.expires_at, monotonic_start + duration)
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
